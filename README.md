# ig-reel-watcher

Zero-cost GitHub Actions watcher for Instagram @ericnomics.

Every 30 minutes it checks the latest Instagram media and keeps only main-feed Reels
(`media_product_type == "REELS"` and `is_shared_to_feed == true`). Trial Reels are ignored.

- If there is no new main-feed Reel, it prints `No new main-feed Reels.` and stops. No webhook call, no commit.
- If there is a new main-feed Reel, it sends a signed webhook to the Grok Bot routine, then commits the new IDs to `last_seen.json`.

`last_seen.json` was seeded with every existing main-feed Reel ID, so older Reels never trigger the webhook.

Repository secrets: `META_IG_ACCESS_TOKEN`, `GROK_WEBHOOK_URL`, `GROK_WEBHOOK_SECRET`.
