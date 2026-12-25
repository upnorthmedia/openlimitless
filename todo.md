# To do

- [investigate] 2026-12-24: A page the pendant never delivers stops freeing at that page for good, because the pendant can only free everything up to a page. Another client saw one such page hold up freeing for two days. Decide whether to give up on a page after it has failed to arrive some number of times.
- [investigate] 2026-12-25: A download begins from the pendant's answers to the app's own two requests. A pendant that leaves the request out of its answers is still copied from, 30 seconds late, using what it said after being asked. Drop that once no firmware is known to need it.
- [investigate] 2026-12-24: AccessorySetupKit. Apple's TN3115 says iOS starts an app again for a Bluetooth event it is waiting on after ending it to free memory, with or without AccessorySetupKit. From iOS 26, only the cases its note 5 marks are kept for apps that use it: a force quit, the Bluetooth button in Control Center, and Airplane Mode.
- [investigate] 2026-12-25: Background sync has only run against the simulated pendant. On a real one, check in Sync history that its own status reports start syncs with the app in the background, how often they come, and that iOS starts the app again for the pendant after ending it.
- [confirmed] 2026-12-24: The first page recorded before the pendant learns the time can show up as a separate, wrongly dated recording under a second long.
- [investigate] 2026-12-25: Confirm that the sync after a full clearing starts from the pendant's new oldest page and is quick.
