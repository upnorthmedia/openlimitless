# To do

- [investigate] 2026-12-24: A page the pendant never delivers stops freeing at that page for good, because the pendant can only free everything up to a page. Another client saw one such page hold up freeing for two days. Decide whether to give up on a page after it has failed to arrive some number of times.
- [investigate] 2026-12-24: A sync starts from any device info and status the pendant sends, including ones it sends unprompted. Freeing only trusts answers to its own requests. Starting a download could do the same if every firmware names the request in its replies.
- [optimization] 2026-12-24: Export or back up recordings. Once the pendant frees them, the phone holds the only copy.
- [investigate] 2026-12-24: AccessorySetupKit. Since iOS 26, Apple's TN3115 says only apps that use it are relaunched for Bluetooth after being closed by the system.
- [investigate] 2026-12-24: Sync while staying connected in the background. Syncs currently start on connection, when the app opens, and from the Sync now button.
- [confirmed] 2026-12-24: The first page recorded before the pendant learns the time can show up as a separate, wrongly dated recording under a second long.
- [investigate] 2026-12-25: Confirm that the sync after a full clearing starts from the pendant's new oldest page and is quick.
