# To do

- [investigate] 2026-12-24: A page the pendant never delivers stops freeing at that page for good, because the pendant can only free everything up to a page. Another client saw one such page hold up freeing for two days. Decide whether to give up on a page after it has failed to arrive some number of times.
- [investigate] 2026-12-25: A download begins from the pendant's answers to the app's own two requests. A pendant that leaves the request out of its answers is still copied from, 30 seconds late, using what it said after being asked. Drop that once no firmware is known to need it.
- [investigate] 2026-12-25: On a real pendant, its own status reports started a background sync every one to two minutes over a quarter of an hour with the phone locked. Still to check in Sync history on a real one: hours in the background, a link that drops and comes back, and that iOS starts the app again for the pendant after ending it.
- [optimization] 2026-12-25: Sync history keeps the newest 500 syncs and rewrites its whole file on every change. At a sync a minute in the background that is about eight hours of history. Once a real pendant shows how often syncs run, settle the limit and append to the file instead of rewriting it.
- [investigate] 2026-12-25: Confirm that the sync after a full clearing starts from the pendant's new oldest page and is quick.
