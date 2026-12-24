# To do

- [investigate] 2026-12-24: Freeing storage has never run on a real pendant. First sync with the build before it, so every page is already saved. Then run this build from Xcode and watch its console (the lines come from subsystem `PendantKit`) to check: the pendant answers device info and status requests while in download mode, it answers the request to free with that request's number, its reported oldest page moves to just past the freed pages, and the next sync starts from there. If it does not answer, the sync ends 10 seconds late and frees nothing.
- [investigate] 2026-12-24: A page the pendant never delivers stops freeing at that page for good, because the pendant can only free everything up to a page. Another client saw one such page hold up freeing for two days. Decide whether to give up on a page after it has failed to arrive some number of times.
- [investigate] 2026-12-24: A sync starts from any device info and status the pendant sends, including ones it sends unprompted. Freeing only trusts answers to its own requests. Starting a download could do the same if every firmware names the request in its replies.
- [optimization] 2026-12-24: Export or back up recordings. Once the pendant frees them, the phone holds the only copy.
- [investigate] 2026-12-24: AccessorySetupKit. Since iOS 26, Apple's TN3115 says only apps that use it are relaunched for Bluetooth after being closed by the system.
- [investigate] 2026-12-24: Sync while staying connected in the background. Syncs currently start on connection, when the app opens, and from the Sync now button.
- [confirmed] 2026-12-24: The first page recorded before the pendant learns the time can show up as a separate, wrongly dated recording under a second long.
