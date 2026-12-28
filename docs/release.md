# Send a version to TestFlight

`scripts/release` builds the app from `main`, signs it, sends it to Apple and asks the iPhone which version it runs. It works from any Mac with Xcode that has what is under [Set up once](#set-up-once). The same upload serves the App Store.

## Each release

Run these in a clean checkout of `main`, after `git fetch`. `3` stands for the new build number, higher than every one sent before, and `My iPhone` for the iPhone's name. Raise `MARKETING_VERSION` in the project first if people should see a new version.

1. **Build it.** This needs no key and no certificate.

   ```sh
   scripts/release build 3
   ```

2. **Save the recordings on the iPhone**, unless a copy of them is recent enough. The iPhone has to be on the same network or on a cable, and unlocked.

   ```sh
   scripts/move-recordings save ~/wordfob-before-3 --app com.upnorthmedia.wordfob --device "My iPhone"
   ```

3. **Ask the owner** whether this version may go out: its number, its commit and what is new. A group with automatic distribution gets it as soon as Apple has processed it.
4. **Send it**, with the key in `APPLE_KEY`. It signs the build, has Apple check it, sends it and waits until Apple has processed it. Then it says until when TestFlight offers the version: 90 days. If Apple refuses the version while processing it, the script fails and gives Apple's reason. After that the app no longer opens, so send the next one before.

   ```sh
   scripts/release upload
   ```

   It stops before Apple's check if the app or its widget came out without the app group, because the widget would stay empty then.

   `scripts/release upload --dry-run` stops after Apple's check and sends nothing. What both print is also in `.build/release/release.log`.

5. **Update the iPhone.** Tap **Update** in TestFlight and open Wordfob once. Never delete the app for an update, because its recordings go with it.
6. **Ask the iPhone** which version it runs. App Store Connect has listed a version as installed while the iPhone still ran the one before, so only this counts.

   ```sh
   scripts/release installed "My iPhone" 3
   ```

7. Save the recordings again, to a new folder. It has to hold at least as many pages as the first one. Both folders are private: delete them when nobody needs them.

Two things need the owner: the yes in step 3, and the update in step 5.

## Set up once

### The key

`APPLE_KEY` is a team key from App Store Connect > Users and Access > Integrations, with the access **Developer**. That is the smallest one that can upload. Such a key reaches every app of the team, and stays valid until it is revoked there.

Keep it in a password manager or a secret store that hands it to the script, as one JSON object. Never put it in a file in the checkout or in a command.

```json
{"key_id": "...", "issuer_id": "...", "key": "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"}
```

### The certificate, the identifiers and the profiles

Without a certificate on the Mac, Xcode has Apple sign the app, and developers report that this takes a key with **Admin** access. So the Mac signs it with its own. The app and its widget are signed one by one and share a folder, the app group, so each has an identifier and a profile of its own. Someone with the Account Holder or Admin role makes all of this at [developer.apple.com](https://developer.apple.com/account/resources/certificates/list), in one team:

1. A certificate of the kind **Apple Distribution**, in the Mac's login keychain together with its private key. Xcode > Settings > Accounts > Manage Certificates makes one too.
2. An **App Group** with the identifier `group.com.upnorthmedia.wordfob`.
3. Two **App IDs**, `com.upnorthmedia.wordfob` and `com.upnorthmedia.wordfob.widget`, each with the capability **App Groups** and that group chosen.
4. Two profiles of the kind **App Store Connect** with that certificate, one for each App ID. Put the downloaded files into `~/Library/Developer/Xcode/UserData/Provisioning Profiles`.

The certificate and the profiles expire after a year. A new certificate also needs new profiles, and so does an App ID whose capabilities changed: a profile from before the widget doesn't have the group. Versions already sent keep working.
