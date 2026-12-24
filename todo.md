# To do

- [investigate] 2026-12-24: Try the Bluetooth layer on a real iPhone and pendant. It has only been compiled, because the simulator has no Bluetooth.
- [investigate] 2026-12-24: Confirm new recordings are not encrypted. The pendant's log says a server key is set, and it held no audio to check.
- [optimization] 2026-12-24: Free pendant storage after a verified copy, as an opt-in. Without it, storage fills up and each sync resends every page.
- [investigate] 2026-12-24: AccessorySetupKit. Since iOS 26, Apple's TN3115 says only apps that use it are relaunched for Bluetooth after being closed by the system.
- [investigate] 2026-12-24: Sync while staying connected in the background. Syncs currently start on connection, when the app opens, and from the Sync now button.
- [investigate] 2026-12-24: Check whether a second download starts at the pendant's oldest page or where the last one stopped. Other projects' notes disagree. If it is the latter, "Sync again" may not recover a lost page.
