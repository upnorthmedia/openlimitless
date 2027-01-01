# Set up Wordfob

This takes you from nothing to a pendant that copies to your iPhone, and a server that backs the recordings up and turns them into text. The app works on its own, so you can stop after [the iPhone app](#1-put-the-app-on-your-iphone) and add a server later.

1. [Put the app on your iPhone](#1-put-the-app-on-your-iphone)
2. [Start the server](#2-start-the-server)
3. [Give it a private address](#3-give-it-a-private-address)
4. [Connect the phone](#4-connect-the-phone)
5. [Look after your backups](#5-look-after-your-backups)

Then: [use it in a browser](#use-it-in-a-browser), [upgrade](#upgrade), [change settings](#settings), [stop or remove it](#stop-or-remove-it), [troubleshooting](#troubleshooting).

## What you need

- A Limitless Pendant. This has been tried on one, with firmware 1.1.20.
- An iPhone with iOS 18 or later. Only if you build the app yourself, a Mac with Xcode too. It has been tried with Xcode 27.1.
- For the server, a Mac or Linux computer that stays on, with `git` and [Docker](https://docs.docker.com/get-started/get-docker/). Windows has not been tried. Intel, AMD and ARM all work. On Linux, use Docker Engine 28 or newer.
- About 3 GB of free disk for the server to start with. Recordings need more as they pile up.

## 1. Put the app on your iPhone

Get [Wordfob from the App Store](https://apps.apple.com/app/wordfob/id6852447951). It is free, and not available in China mainland. Then go on with [the first start](#the-first-start).

### Build it yourself

With a Mac and Xcode you can run the newest code instead, which can be ahead of the App Store. Your build has a bundle identifier of its own, so iOS takes it for another app than the one from the App Store. Each has its own recordings, and both would clear the pendant, so connect it to only one of them.

On the Mac:

```sh
git clone https://github.com/upnorthmedia/wordfob.git
cd wordfob
```

1. In Xcode > Settings > Accounts, add your Apple Account.
2. Create `Local.xcconfig` next to `Pendant.xcodeproj` with the line `DEVELOPMENT_TEAM = <your team ID>`. Git ignores this file. Open `Pendant.xcodeproj`. You can instead choose your team under Signing & Capabilities. Apple gives each bundle identifier to one team, so add a second line with one of your own: `APP_ID = <your identifier>`. The widget and the group it shares with the app get theirs from it.
3. Connect the iPhone and turn on Settings > Privacy & Security > Developer Mode.
4. Choose the iPhone as the destination and run.

The app is called **Wordfob** on the iPhone.

With a free Apple Account the app stops opening after 7 days and has to be run from Xcode again.

### The first start

To look around first, tap **Try sample recordings**. It needs no pendant and no server: a simulated pendant brings three made-up conversations with summaries, and transcripts you can search and ask, and a recording without words. They stay apart from your own recordings and are deleted when you tap **Leave samples**.

Open the app and tap **Connect pendant**. The app first says what is recorded and where it goes. Tap **Agree and connect**, then pick your pendant in the sheet iPhone shows, and if it asks to pair, tap **Pair**. The pendant pairs with one device at a time, and it may not be discoverable while charging. If it is still paired to another device, see [the pendant didn't pair](#the-pendant-didnt-pair).

Before you do, read [Safety](../README.md#safety): once recordings are saved on the phone, the app frees them from the pendant, and until a server has them the phone holds the only copy.

### When it syncs

Once a pendant is connected, recordings keep moving to the phone with the app in the background.

- The pendant reports its status by itself now and then. When that shows a page finished since the last sync, the app asks the pendant who it is and what it holds, and copies the new pages. A page is how the pendant stores audio. The download begins from the answers to those two requests, not from the report. Answers that leave out which request they answer are used only after the pendant has had 30 seconds to send ones that say.
- A download makes the pendant send everything it still holds, so after a sync its reports start the next one only after a wait: a minute, or ten times as long as the last sync took if that is longer. Opening the app and **Sync now** do not wait.
- While it is looking for the pendant, the app always has a link to it or a connect request waiting with iOS. It ends a link itself only when you stop it, or when pairing fails in a way only you can fix. A link that stops working is started again without being dropped. When the pendant comes back into range, iOS connects and wakes the app, or starts it again if it had ended it to free memory, and the sync follows.

**Sync history**, under the pendant in **Settings**, lists every sync: when it started, what started it, whether the app was in the background, how many pages it copied and freed, and how it ended. A sync that was cut off because iOS ended the app is listed with the pages it had copied by then.

From iOS 26, iOS also starts the app again for the pendant after someone swipes it away in the app switcher, uses the Bluetooth button in Control Center or turns on Airplane Mode, but only if the pendant was set up through Apple's AccessorySetupKit. The app does that:

- A new pendant is set up in Apple's sheet when you tap **Connect pendant**.
- A pendant that was paired before is moved over the first time you open the app, without pairing it again. iOS may do that without showing anything.
- If Apple's sheet is closed, refused or never appears, the app connects as it did before, and **Settings** says that syncing stops when you swipe the app away. **Finish setup** there tries again.

Once the pendant is set up, forgetting it in Settings > Bluetooth also removes it from the app.

iOS does not start the app again after Bluetooth is turned off in Settings, or after a restart until the phone has been unlocked once. Opening the app gets it going again. Apple's [TN3115](https://developer.apple.com/documentation/technotes/tn3115-bluetooth-state-restoration-app-relaunch-rules) has the rules.

This has run on a real pendant and an iPhone with iOS 27. A pendant paired before was moved over without pairing it again. Overnight, the app ran 183 syncs in 10 hours in the background and connected again by itself each time the link dropped. After it was swiped away, iOS started it again within two minutes and it synced. Apple's sheet has also set up a new pendant.

Turn Bluetooth on before you tap **Connect pendant**. On iOS 27, when the sheet turned it on itself, iOS left the sheet's search running after the sheet closed. See ["Bluetooth is off", though it's on](#bluetooth-is-off-though-its-on).

## 2. Start the server

On the computer that will run it:

```sh
git clone https://github.com/upnorthmedia/wordfob.git
cd wordfob
server/scripts/setup
docker compose up --detach --wait
```

`server/scripts/setup` writes your settings to `.env`, with a generated database password. In a terminal it asks for two things it cannot find out, and Enter skips either one:

- **The private https address your iPhone will use.** With Tailscale it finds this by itself. See [the next step](#3-give-it-a-private-address).
- **A folder for backups on another disk.** Without one they stay in Docker's storage, on the same disk as everything else. See [backups](#5-look-after-your-backups).

Then it makes a recovery key that locks your backups, so that nobody else can read them. It shows the key once and asks for the last part of it back. Keep it away from the server: [without it and the server, nobody can open a backup](backups.md#what-a-lost-key-costs). Docker has to be running for this. Type `no` to leave backups unlocked.

It also says whether the disk with the server's data, and the disk with your backups, are encrypted. It goes on either way. [Encrypt the disks that hold your recordings](encryption.md) says how, and why an encrypted server waits for its password [after a restart](encryption.md#after-a-restart).

It is safe to run again: it only adds what is missing. The first time, it or the first start downloads about 600 MB. `docker compose up` also works without the setup script, but backups are not locked then.

Check that it runs:

```sh
curl http://127.0.0.1:8080/healthz
```

The answer should hold `"status":"ok"`. A minute after the first start, `"backups"` should be `"ok"` too.

The server listens only on the computer it runs on, never on your network. Keep it that way: it holds recordings of people's conversations.

## 3. Give it a private address

The iPhone connects over HTTPS. [Tailscale](https://tailscale.com) is the least to set up and works away from home:

1. In Tailscale's [admin console](https://login.tailscale.com/admin/dns), turn on MagicDNS and HTTPS Certificates.
2. Install Tailscale on the server's computer and sign in.
3. In the `wordfob` folder, run `server/scripts/setup` again if it did not find the address the first time, then `docker compose up --detach --wait`.
4. Turn on Serve. On Linux, put `sudo` in front.

   ```sh
   tailscale serve --bg 8080
   ```

5. On the iPhone, install Tailscale, sign in to the same account and leave it connected.

`tailscale serve status` should list your address and say `tailnet only`. Never use `tailscale funnel` for this server: it opens the address to the whole internet.

[Reach your server privately](private-access.md) has the details, what to do when something else already uses Serve, and how to use your own HTTPS proxy, such as Caddy or nginx, instead of Tailscale.

Then, on the iPhone, open `https://<your address>/healthz` in Safari. It should show `"status":"ok"`.

## 4. Connect the phone

On the server's computer:

```sh
docker compose exec api wordfob pair
```

In the app, open **Settings**, tap **Not connected** under Server, then **Scan QR code**. The iPhone's camera works too, and the address and code are printed as text if you'd rather type them. A code works once, within 10 minutes. Making another one ends it, and so do 10 wrong tries.

From then on the app backs up by itself: after each sync, when the app opens and when the network returns. **Settings** says where that stands, and so does each recording. iOS decides when uploads go on while the app is in the background, so they can take longer then.

**Backed up** means your server has answered that it stored every page saved on this iPhone, each matching its hash. Backing up deletes nothing, and the app cannot copy recordings back from the server.

Transcripts appear as the server finishes them. The first one also downloads the speech model, about 530 MB, from Hugging Face. The server then works out who said what, on the same computer, with two more models, 33 MB together.

A signed-in browser shows these codes too, and can shut a phone out: see [Use it in a browser](#use-it-in-a-browser). From the command line:

```sh
docker compose exec api wordfob devices list
docker compose exec api wordfob devices revoke <id>
```

A revoked phone is refused from its next request on. What it backed up stays on the server.

## 5. Look after your backups

The server backs its database up when it first starts and then once a day, keeps the last 7, and restores each one into a second database to prove that it works. A backup holds the pages from the pendant exactly as they came, the recordings and transcripts made from them, and the connected phones and tools.

**Lock them with a recovery key.** Without one, whoever can read the file can read your recordings. `server/scripts/setup` makes the key in a terminal, and `docker compose run --rm recovery-key` shows it again. [Lock backups with a recovery key](backups.md#lock-backups-with-a-recovery-key) says where to keep it and what losing it costs.

**Put them on another disk.** Run `server/scripts/setup` in a terminal and give it a folder there when it asks, then `docker compose up --detach --wait`. It asks only while `.env` has no `WORDFOB_BACKUP_FOLDER`.

**Check them** with `curl http://127.0.0.1:8080/healthz`. `"backups"` is `ok`, `none` before the first, `late` or `failed`. See [backups are failed or late](#backups-are-failed-or-late).

**Make one now:**

```sh
docker compose exec backup wordfob backup --now
```

### Put a backup back

This replaces everything in the live database with what is in the backup.

1. List the backups, newest first, and choose one marked `restore checked`. The time in each name is UTC.

   ```sh
   docker compose exec backup wordfob restore
   ```

2. Stop the parts that use the database, restore, and start them again.

   ```sh
   docker compose stop api worker
   docker compose exec backup wordfob restore <file> --replace-live-database
   docker compose up --detach --wait
   ```

If the backup is locked with a recovery key that this server does not have, it asks for that key. The live database is backed up first, so you can undo a restore by restoring that file. Afterwards phones check all their pages again and send what the server no longer has. A phone connected after the backup was made has to be connected again, and a [tool's token](mcp.md) made after it has to be made again.

To move the server to another computer, or for the settings behind all this, see [Back up your server, and put a backup back](backups.md). When you move, choose the file you copied: the new computer has already made a backup of its own, which is newer.

## Use it in a browser

Open the server's private https address, the same one the phone uses, in Safari, Chrome or Firefox on any computer or phone that can reach it. Recordings are listed by day. Those in which nobody was heard stay out of the list until you turn on **Show recordings without words**. Press a word in a transcript to hear it, or search all of them at once.

Sign in with a code from the same command, `docker compose exec api wordfob pair`. The browser is then a device like a phone: `devices list` shows it, and `devices revoke` signs it out. It is also signed out when nobody has used it for 90 days.

**Server**, beside **Sign out**, opens a page about the server itself. It saves you the command line for:

- **Devices.** See when each phone and browser was last used, and revoke one you no longer have. **Pair a device** shows a new QR code, so the next phone or browser needs no command.
- **Tools.** See when Claude and other [tools you let in](mcp.md) were last used, and revoke one. A tool has access of its own: revoking a laptop leaves the tools on it let in.
- **Storage.** How much the pendant's pages, the audio and the whole database take.
- **Backups.** When the last one was made and last passed its check, and a button to back up now. Putting one back stays [a command](backups.md#put-a-backup-back).
- **Jobs.** What the server is working on, and what failed after 5 tries. **Try again** gives one job 5 more.

It also lists who changed what there, and when.

## Upgrade

The server runs the image built from `main`. To upgrade it, get the new files and the new image together, in the `wordfob` folder:

```sh
git pull
docker compose pull
docker compose up --detach --wait
```

When the new version has to change the database, the server backs it up first and tries the change on a copy. If anything goes wrong, the database stays as it was. [What an update does first](backups.md#what-an-update-does-first) says how to watch that.

If you set the server up before there were recovery keys, run `server/scripts/setup` in a terminal once after upgrading. It makes one, and [locks your backups](backups.md#lock-backups-with-a-recovery-key) from then on.

To run the version before again, without losing a recording: [Go back to the version before](backups.md#go-back-to-the-version-before).

**If your server is from when this project was called OpenLimitless**, these commands upgrade it too, in the folder it is in. [What the new name changes](#if-your-server-was-called-openlimitless) is below.

A transcript that was being made goes on afterwards, at most a few minutes of audio before the place it had reached. So do speaker labels.

**Another engine or model starts an unfinished transcript over.** That also happens once with the update that makes Cohere Transcribe the default, if your `.env` names no engine and no Whisper model. Finished transcripts stay as they are. To keep Whisper, add this line to `.env` before `docker compose up`:

```sh
WORDFOB_TRANSCRIBE_ENGINE=faster-whisper
```

If you transcribe on a GPU, start the server with the same files as before: [gpu.md](gpu.md) has the command. With Whisper it also builds the image on your computer, so there it takes the place of the last two commands.

The iPhone updates an app from the App Store by itself, or when you tap **Update** there. If you built it yourself, run `git pull` on the Mac, then run it from Xcode again. Recordings on the iPhone stay as long as the bundle identifier does.

**If you once changed the bundle identifier in Xcode**, write it into `Local.xcconfig` as `APP_ID = <your identifier>` and undo the change in `Pendant.xcodeproj` before you pull.

**If your app is still called Pendant**, set `APP_ID` in `Local.xcconfig` to the bundle identifier it was installed with, `dev.cody.pendant` or your own, before you run it. With another identifier the iPhone adds a second app that starts empty, and you can [move your recordings to it](#move-your-recordings-from-pendant-to-wordfob). Deleting the first one deletes its recordings.

### Move your recordings from Pendant to Wordfob

An app with a new bundle identifier starts empty, it cannot copy recordings back from the server, and the pendant no longer has what the old app cleared from it. `scripts/move-recordings` takes the recordings, what you deleted and the sync history from the old app to the new one, through a folder on your Mac. It checks every page against its hash and stops at the first thing that doesn't match. It never changes the old app. It has moved the recordings of a real iPhone with iOS 27.

You need the Mac with Xcode, [uv](https://docs.astral.sh/uv/), and free space for about four times what the recordings take, while it compares them. Install both apps from Xcode: iOS keeps the files of an app from the App Store closed. A Wordfob from TestFlight worked too.

1. In Pendant, wait until **Settings** says **Backed up**, if you have a server.
2. Disconnect the pendant from the old app. Two connected apps would each clear recordings that only one of them has, and whatever Pendant copies after step 4 is not moved. Take the pendant out of the iPhone's range, wait until **Settings** says **Looking for your pendant**, and tap **Stop looking**. If the pendant has to stay near, turn Bluetooth off in the iPhone's Settings app instead, not in Control Center, and leave it off until step 8. Don't open Pendant again after that, because it connects whenever it opens.
3. Install Wordfob from Xcode, as in [step 1](#1-put-the-app-on-your-iphone), and open it once. Don't connect the pendant yet. **Settings** has to say **Not connected** under Server. If it names a server, open it and tap **Disconnect from server**: with a server, Wordfob would send it the recordings as soon as you open it. iPhone keeps that connection even when an app is deleted, so look again whenever you reinstall Wordfob.
4. Connect the iPhone to the Mac with a cable and unlock it. In the `wordfob` folder, copy the recordings to a new folder. Don't put it on the Desktop or in Documents, which iCloud may copy.

   ```sh
   scripts/move-recordings save ~/pendant-recordings
   ```

5. Put them into Wordfob. Both commands say how many pages they checked, and the two numbers are the same.

   ```sh
   scripts/move-recordings load ~/pendant-recordings
   ```

6. Open Wordfob and look for your recordings. Then run the `load` command again. It finds the recordings there, compares them once more and changes nothing.

   If you want Wordfob from TestFlight, change to it now, before the pendant is connected. TestFlight didn't install it over one from Xcode with the same version, so that one has to go first. Delete it only if this second `load` said that Wordfob holds all pages, and no pendant was ever connected to it. Otherwise stop, because it may have recordings that are nowhere else. Don't delete Pendant. Then install the one from TestFlight, open it once, look at the server as in step 3, and repeat steps 5 and 6.

7. [Connect Wordfob to your server](#4-connect-the-phone) with a new code. The connection doesn't move, because the iPhone keeps it where only the old app can read it. Wordfob then sends every page again, because it doesn't know what Pendant sent. The server keeps one copy of each.
8. Turn Bluetooth on again if you turned it off, and tap **Connect pendant** in Wordfob.

If your apps have other bundle identifiers, add `--app` and the identifier to each command. `save` is about the old app and `load` about the new one.

`load` writes only to a Wordfob that has no recordings, no deletions and no syncs, and says `Copying to Wordfob` when it starts to.

- If no `load` got that far, nothing was written. Don't delete Wordfob: what it has may be nowhere else.
- If one did and then stopped, Wordfob may have only a part of your recordings. As long as no pendant was connected to it since, everything in it is also in the folder on your Mac. Then delete Wordfob, repeat step 3, with its look at the server, and run `load` again.

Keep Pendant until Wordfob has synced and says **Backed up**. **Deleting Pendant deletes its recordings, and iOS may then forget the pendant for Wordfob too.** This has not been tried. If it happens, connect the pendant again, and if that fails, see [the pendant didn't pair](#the-pendant-didnt-pair). Once Pendant is gone, delete the folder on your Mac, because anyone who can read it can hear your recordings, and [revoke the old phone](#4-connect-the-phone) on the server.

### Keep a copy of the recordings

For a private copy to keep, such as before an update, `save` works while the pendant stays connected. You need what [a move](#move-your-recordings-from-pendant-to-wordfob) needs. Connect the iPhone to the Mac with a cable and unlock it, then name the app and a new folder:

```sh
scripts/move-recordings save ~/wordfob-recordings --app com.upnorthmedia.wordfob
```

It closes nothing. It keeps the copy only if it is what the app held at one moment: if the app changed its files too much while they were copied, it says so and keeps nothing, and you run it again. Pages the app copies after that moment are not in the folder, which is why a move disconnects the pendant first. Anyone who can read the folder can hear your recordings.

## If your server was called OpenLimitless

That was this project's name until the end of December 2026. A server from before keeps everything when you [upgrade](#upgrade) it: recordings, transcripts, backups, settings, and the phones and browsers that are connected. Nothing has to be done at once.

- **Its storage.** Run `server/scripts/setup` once, in the folder the server is in. It writes the name Docker has for the storage to `.env`, as `COMPOSE_PROJECT_NAME`. From then on you can give the folder another name. If you did that before, see [the server is empty](#the-server-is-empty).
- **Its settings** start with `WORDFOB_` now. Leave those in your `.env` as they are: one that starts with `OPENLIMITLESS_` still counts, as long as there is no line with its new name. `docker compose logs api` names them.

  To give them their new names anyway, first [upgrade](#upgrade) the server, with `git pull` too. A version from before reads only the old names, and so does a `compose.yaml` from before. Both are new when `docker compose exec api wordfob --help` works and `docker compose logs api` says nothing about `compose.yaml`. Then change `.env`:

  1. Delete the line `OPENLIMITLESS_SERVER_NAME=OpenLimitless` if it is there. `server/scripts/setup` wrote it by itself, and under its new name it would bring the old name back to your phones. A name you chose stays.
  2. If a setting is there under both names, delete the line with the old one. It no longer counts, even if the new one has nothing after the `=`.
  3. In every other line that starts with `OPENLIMITLESS_`, write `WORDFOB_` in its place.
  4. Run `docker compose up --detach --wait`.
- **Its command** is `wordfob`. `openlimitless` still works.
- **Its image** is `ghcr.io/upnorthmedia/wordfob`. If you keep to one version with `OPENLIMITLESS_IMAGE`, or with `WORDFOB_IMAGE` since you [went back](backups.md#go-back-to-the-version-before), that one still runs until you remove the line. If it is from before the new name, it reads only the settings with the old ones, so change those while it runs.
- **Its backups** start with `wordfob-`. Those that start with `openlimitless-` are listed, restored and deleted in their turn like the others.

The project's address changed too. The old one leads to the new one, and this puts the new one into your copy:

```sh
git remote set-url origin https://github.com/upnorthmedia/wordfob.git
```

## Settings

These are lines in `.env`. After changing any, run `docker compose up --detach --wait`. A restart alone does not read them again.

| Setting | What it does | Without it |
| --- | --- | --- |
| `WORDFOB_PUBLIC_URL` | The address the pairing code gives a phone | None, and `pair` says to set it |
| `WORDFOB_PORT` | The port on the server's computer | 8080 |
| `WORDFOB_SERVER_NAME` | What phones call this server | Wordfob |
| `WORDFOB_TIME_ZONE` | Where one day ends, for the daily recap | UTC |
| `WORDFOB_TRANSCRIBE_ENGINE` | `cohere`, `dots-scribe` for conversations in English, `faster-whisper` for about 100 languages, or `parakeet`: [transcription.md](transcription.md) | `cohere` |
| `WORDFOB_TRANSCRIBE_SIZE` | Which Cohere model: `large` makes a few fewer mistakes than `nano`, takes over three times as long and needs more memory | `nano` |
| `WORDFOB_TRANSCRIBE_LANGUAGE` | The language everyone speaks, such as `en`. Cohere and Whisper then no longer guess it | The engine works it out |
| `WORDFOB_TRANSCRIBE_MODEL` | Which Whisper model: `tiny` and `base` are faster, `large-v3-turbo` hears better. Naming one also chooses Whisper, if no engine is named | `small` |
| `WORDFOB_TRANSCRIBE_COMPUTE_TYPE` | `float16`, or `float32` where a GPU has no `float16` | `int8` on the CPU |
| `OMP_NUM_THREADS` | CPU threads for speech recognition. More can be faster on a computer with cores to spare. On a busy one they wait for each other, and transcription can nearly stop. [dots.scribe-mini](transcription.md#conversations) needs about 4 | 1 |

`docker compose up` also reads `WORDFOB_IMAGE`, to keep to one version of the image, and `COMPOSE_PROJECT_NAME`, which is how Docker finds this server's storage. `server/scripts/setup` writes that one, and [with another name the server is empty](#the-server-is-empty). The backup settings are in [backups.md](backups.md#settings).

- **A GPU** transcribes several times faster: [Transcribing on an NVIDIA GPU](gpu.md).
- **Names and other words it should know** go in a list, and older recordings can be transcribed again: [transcription.md](transcription.md).
- **Speaker labels** say who said each line, and the server learns the voice of anyone you name. Give a name in the iPhone app or the web app, by pressing "Speaker 1" where they speak. [speakers.md](speakers.md) says how well it works and what is kept about a voice.
- **Titles, summaries, a daily recap and answers to your questions** need a language model you choose. It is off until then: [summaries.md](summaries.md). A local model keeps the words of your transcripts on your own computers. A hosted model is sent them. To ask, type the question into the search, then press Ask it as a question on the iPhone, or Ask above the results in the browser.
- **Claude and other tools** can search your recordings and read them, each with a token you make for it: [mcp.md](mcp.md). They can change nothing. The words a tool reads go to the company that runs its model, unless that runs on your own computer.
- **Your recordings as files**, all of them or some days: [export.md](export.md).
- **More workers, or audio files in an S3-compatible bucket** are optional: [scaling.md](scaling.md). A bucket somewhere else receives your recordings' audio.
- **Search** goes by meaning as well as by words. A small model in the server's image does this on the CPU and takes about 0.4 GB of memory in each of the API and the worker once used.

## Stop or remove it

```sh
docker compose down
```

This stops the server and keeps everything. `docker compose up --detach --wait` starts it again.

`docker compose down --volumes` also **deletes the database, the recordings on the server, its copy of the recovery key and any backups kept in Docker's storage**. Backups in a folder of your own stay, and only the key you kept opens the locked ones, so [check your copy](backups.md#check-your-copy-before-you-erase-a-server) first. [Reach your server privately](private-access.md#tailscale) says how to turn the address off.

## Troubleshooting

Start here, in the `wordfob` folder:

```sh
docker compose ps
curl http://127.0.0.1:8080/healthz
docker compose logs api worker backup db
```

### The port is already allocated

`docker compose up` says `Bind for 127.0.0.1:8080 failed: port is already allocated` when something else uses that port. Put `WORDFOB_PORT=8081`, or any free port, in `.env` and start again. Give Tailscale or your proxy the same port.

### A second copy changes the first one

Docker tells servers apart by `COMPOSE_PROJECT_NAME` in `.env`, or without that line by the name of the folder that holds `compose.yaml`. Two copies with the same name are one server with one database, whichever you run the commands from. Give the second folder another name, don't copy `.env` to it, and run `server/scripts/setup` there.

### The server is empty

The recordings are gone, phones and browsers have to connect again, and `pair` says that the server is new. Or the server does not start, and `docker compose logs db` says that Docker has no storage for it. Then Docker is looking under another name, usually because the folder was renamed and `.env` has no `COMPOSE_PROJECT_NAME`. The recordings are still there, under the first name:

1. Stop the empty server. This deletes nothing.

   ```sh
   docker compose down
   ```

2. List the servers Docker has storage for. The name you need is what comes before `_database`, such as `openlimitless` or whatever the folder was called. The empty server may be in the list too, under the name the folder has now.

   ```sh
   docker volume ls --quiet | grep '_database$'
   ```

3. Put it in `.env`, in place of any other `COMPOSE_PROJECT_NAME`:

   ```sh
   COMPOSE_PROJECT_NAME=openlimitless
   ```

4. Start it with `docker compose up --detach --wait`. Phones and browsers that were connected still are.

If the server does not start and it really has to start empty, such as on another computer, its `.env` came from an older server. The settings there need their new names before the first start. Nothing has to be upgraded for that, because only a new `compose.yaml` refuses to start.

1. If a line with `WORDFOB_IMAGE` or `OPENLIMITLESS_IMAGE` keeps the server to one version, that version has to know the new names. Delete the line unless this lists the server's commands:

   ```sh
   docker run --rm <image> wordfob --help
   ```

2. Change the rest as in steps 1 to 3 for [its settings](#if-your-server-was-called-openlimitless).
3. Start the server with `docker compose up --detach --wait`.

### `pair` does not know the address

Add `WORDFOB_PUBLIC_URL=https://<your address>` to `.env` and run `docker compose up --detach --wait`.

### The phone says the code does not work

It is used, older than 10 minutes, replaced by a newer one, or there were 10 wrong tries. Run `docker compose exec api wordfob pair` again.

### The phone cannot reach the server

- Open `https://<your address>/healthz` in Safari on the iPhone.
- With Tailscale, check that the iPhone is connected to it, and that `tailscale serve status` on the server's computer lists the address.
- With your own proxy and its own certificate authority, check that the iPhone [trusts it](private-access.md#your-own-https-proxy).

### The app says the server no longer accepts this iPhone

The phone was revoked, or the server was restored to a backup made before it was connected. Connect it again with a new code.

### `healthz` says `unavailable`

`"database"` in the same answer says which of these it is:

- `unreachable`: the API cannot reach the database. `docker compose up --detach --wait` starts whatever stopped, and `docker compose logs db` says why it did.
- `not_upgraded`: a new version has not upgraded the database yet, and nothing in it has changed. `docker compose logs backup` says why. See [What an update does first](backups.md#what-an-update-does-first).

### No transcript appears

The first one waits for the speech model to download. `docker compose logs worker` shows what the worker is doing. A recording that could not be transcribed, after 5 tries or after one that no other would change, says why on the web app's [Server page](#use-it-in-a-browser), where you can try it again. This tries all of those again, and the speaker labels that failed:

```sh
docker compose exec worker wordfob retry-transcripts
```

A recording made while the pendant was set to encrypt audio for another app cannot be played or transcribed.

### Backups are `failed` or `late`

`docker compose logs backup` says why. If they go to another disk, connect it, then run `docker compose restart backup`. On a Mac, quit Docker Desktop before you eject that disk.

If the server has lost its recovery key, it makes no backups until it has one again. Type the newest one you kept with `docker compose run --rm recovery-key enter`. See [What a lost key costs](backups.md#what-a-lost-key-costs).

### The pendant didn't pair

It is probably still paired to another device, or plugged into USB. Unplug it. To move a pendant from another phone, this worked on a real one with firmware 1.1.20 and left its stored pages in place:

1. Connect the pendant to a computer over USB and open its serial console at 115200 baud.
2. Type `ble unpair` and wait for `Unpaired BLE devices`. **Type nothing else: the same console can erase the pendant.**
3. On the iPhone, forget Pendant in Settings > Bluetooth if it is listed, then turn Bluetooth off and on.
4. Unplug the pendant and connect from the app.

### "Bluetooth is off", though it's on

Restart the iPhone, then open the app. Your saved recordings and the pendant's stay where they are, so there is no need to forget the pendant or delete the app.

iOS sometimes leaves the search of Apple's setup sheet running after the sheet has closed. That search can't find a pendant that is connected, so within about 20 seconds iOS counts it as lost, ends the connection and tells the app that Bluetooth is off. The app asks again and reconnects by itself, but iOS goes on ending the connection. **Settings** says so when it happens more than once.

The same leftover search keeps the sheet from adding a pendant: it finds nothing, although the pendant is nearby. If you have already forgotten the pendant, restart the iPhone, check that Bluetooth is on, and tap **Connect pendant**.

### Recordings stop arriving on the phone

Open the app. See [when it syncs](#when-it-syncs) for what keeps iOS from starting it again, and **Sync history** for what the last syncs did.
