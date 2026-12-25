#!/usr/bin/env python3
"""Watch @ericnomics for brand-new main-feed Instagram Reels and notify Grok Bot.

Runs on GitHub Actions with the Python standard library only.

- Reads the latest media from the Meta Graph API.
- Keeps only main-feed Reels: media_product_type == "REELS" and is_shared_to_feed is True.
- Compares against last_seen.json.
- No new Reels: prints "No new main-feed Reels." and exits 0. No webhook call.
- New Reels: POSTs a signed webhook, and only after a 2xx response adds the new IDs
  to last_seen.json so the workflow can commit it.

Required env: META_IG_ACCESS_TOKEN, GROK_WEBHOOK_URL, GROK_WEBHOOK_SECRET.
Optional env: DRY_RUN=1 detects new Reels but never calls the webhook or writes last_seen.json.
Secrets are never printed.
"""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

IG_USER_ID = "17841455183316244"
GRAPH_BASE = "https://graph.facebook.com/v21.0"  # same host/version as check_ig_reels.py
FIELDS = "id,media_product_type,is_shared_to_feed,timestamp,permalink"
PAGE_SIZE = 25
MAX_PAGES = 4  # 100 most recent media; plenty for a 30-minute cadence
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last_seen.json")
TIMEOUT = 30


def fail(msg, code=1):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(code)


def env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        fail(name + " is not set")
    return v


def scrub(text, *secrets):
    text = str(text)
    for s in secrets:
        if s:
            text = text.replace(s, "[REDACTED]")
    return text


def http_get_json(url, token):
    req = urllib.request.Request(url, headers={"User-Agent": "ig-reel-watcher"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            msg = (body.get("error") or {}).get("message", "")
        except Exception:
            msg = ""
        fail(scrub("Graph API HTTP %s: %s" % (e.code, msg), token))
    except urllib.error.URLError as e:
        fail(scrub("Graph API request failed: %s" % e.reason, token))


def fetch_recent_media(token):
    params = urllib.parse.urlencode({
        "fields": FIELDS,
        "limit": PAGE_SIZE,
        "access_token": token,
    })
    url = "%s/%s/media?%s" % (GRAPH_BASE, IG_USER_ID, params)
    items = []
    pages = 0
    while url and pages < MAX_PAGES:
        data = http_get_json(url, token)
        items.extend(data.get("data", []))
        url = (data.get("paging") or {}).get("next")
        pages += 1
    return items


def is_main_feed_reel(m):
    return m.get("media_product_type") == "REELS" and m.get("is_shared_to_feed") is True


def load_state():
    if not os.path.exists(STATE_PATH):
        fail("last_seen.json is missing; refusing to run so old Reels cannot trigger the webhook")
    with open(STATE_PATH) as f:
        state = json.load(f)
    if not isinstance(state.get("seen_ids"), list) or not state["seen_ids"]:
        fail("last_seen.json has no seen_ids; refusing to run")
    return state


def sign(secret, t, body):
    return hmac.new(secret.encode("utf-8"), (t + "." + body).encode("utf-8"), hashlib.sha256).hexdigest()


def post_webhook(url, secret, payload):
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    t = str(int(time.time()))
    sig = sign(secret, t, body)
    req = urllib.request.Request(
        url,
        data=body.encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": "t=%s,v1=%s" % (t, sig),
            "User-Agent": "ig-reel-watcher",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status
    except urllib.error.HTTPError as e:
        fail(scrub("Webhook returned HTTP %s; last_seen.json not updated" % e.code, secret, url))
    except urllib.error.URLError as e:
        fail(scrub("Webhook request failed: %s; last_seen.json not updated" % e.reason, secret, url))


def main():
    token = env("META_IG_ACCESS_TOKEN")
    dry_run = os.environ.get("DRY_RUN", "") == "1"
    state = load_state()
    seen = set(state["seen_ids"])

    media = fetch_recent_media(token)
    main_feed = [m for m in media if is_main_feed_reel(m)]
    new = [m for m in main_feed if m.get("id") not in seen]
    new.sort(key=lambda m: m.get("timestamp") or "")  # oldest first

    if not new:
        print("No new main-feed Reels.")
        return

    latest = max(new, key=lambda m: m.get("timestamp") or "")
    payload = {
        "event": "new_main_feed_reel",
        "reel_ids": [m["id"] for m in new],
        "latest_permalink": latest.get("permalink", ""),
    }
    print("New main-feed Reels found: " + ", ".join(payload["reel_ids"]))

    if dry_run:
        print("DRY_RUN=1: webhook not called, last_seen.json not changed.")
        print(json.dumps(payload, separators=(",", ":")))
        return

    url = env("GROK_WEBHOOK_URL")
    secret = env("GROK_WEBHOOK_SECRET")
    status = post_webhook(url, secret, payload)
    if not (200 <= status < 300):
        fail("Webhook returned HTTP %s; last_seen.json not updated" % status)
    print("Webhook delivered (HTTP %s)." % status)

    state["seen_ids"] = state["seen_ids"] + [m["id"] for m in new]
    if (latest.get("timestamp") or "") > (state.get("latest_timestamp") or ""):
        state["latest_timestamp"] = latest["timestamp"]
        state["latest_id"] = latest["id"]
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    os.replace(tmp, STATE_PATH)
    print("last_seen.json updated.")


if __name__ == "__main__":
    main()
