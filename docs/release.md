# Send a version to TestFlight

`scripts/release` builds the app from `main`, signs it, sends it to Apple and asks the iPhone which version it runs. It works from any Mac with Xcode that has what is under [Set up once](#set-up-once). The same upload serves the App Store.

## Each release

Run these in a clean checkout of `main`, after `git fetch`. `3` stands for the new build number, higher than every one sent before, and `My iPhone` for the iPhone's name. Raise `MARKETING_VERSION` in the project first if people should see a new version.

1. **Build it.** This needs no key and signs nothing.

   ```sh
   scripts/release build 3
   ```

2. **Save the recordings on the iPhone**, unless a copy of them is recent enough. The iPhone has to be on the same network or on a cable, and unlocked.

   ```sh
   scripts/move-recordings save ~/wordfob-before-3 --app com.upnorthmedia.wordfob --device "My iPhone"
   ```

3. **Ask the owner** whether this version may go out: its number, its commit and what is new. A group with automatic distribution gets it as soon as Apple has processed it.
4. **Send it**, with the key in `APPLE_KEY`. It signs the build, has Apple check it, sends it and waits until Apple has processed it. Then it says until when TestFlight offers the version: 90 days. After that the app no longer opens, so send the next one before.

   ```sh
   scripts/release upload
   ```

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

### The certificate and the profile

Without a certificate on the Mac, Xcode has Apple sign the app, and developers report that this takes a key with **Admin** access. So the Mac signs it with its own. Someone with the Account Holder or Admin role makes both at [developer.apple.com](https://developer.apple.com/account/resources/certificates/list):

1. A certificate of the kind **Apple Distribution**, in the Mac's login keychain together with its private key. Xcode > Settings > Accounts > Manage Certificates makes one too.
2. A profile of the kind **App Store Connect** for `com.upnorthmedia.wordfob` with that certificate. Put the downloaded file into `~/Library/Developer/Xcode/UserData/Provisioning Profiles`.

Both expire after a year. A new certificate also needs a new profile. Versions already sent keep working.
