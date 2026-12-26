# OpenLimitless

Keep using a Limitless Pendant without Limitless.

- An iPhone app moves recordings off the pendant over Bluetooth, stores them on the phone and plays them back. It works on its own.
- A server you run yourself backs the recordings up, turns the speech into text and lets you search it from the app. It is optional.

Neither needs an account, and your recordings stay on your own devices. Their words leave them only if you choose a hosted model to write summaries. `ROADMAP.md` says what works and what comes next.

This is an independent project. It is not affiliated with or endorsed by Limitless or Meta. It has been tried on one pendant, with firmware 1.1.20.

## Quick start

First put the app on your iPhone, which takes a Mac with Xcode: see [Run on an iPhone](#run-on-an-iphone).

Then start the server on any computer with [Docker](https://docs.docker.com/get-started/get-docker/) that stays on, Intel, AMD or ARM:

```sh
git clone https://github.com/upnorthmedia/openlimitless.git
cd openlimitless
server/scripts/setup
docker compose up --detach --wait
```

`server/scripts/setup` asks for the private https address your iPhone will use. If you use Tailscale, it finds the address itself, and `tailscale serve --bg 8080` turns it on. [docs/private-access.md](docs/private-access.md) covers both that and your own HTTPS proxy.

Last, connect the phone:

```sh
docker compose exec api openlimitless pair
```

In the app, tap Server, then Scan QR code. From then on it backs up by itself, and transcripts appear as the server finishes them.

## Safety

The pendant holds about 35 hours of audio and stops recording when full. So, like the Limitless app did, this app copies recordings to the phone and then tells the pendant to free the pages it copied. Nobody has to ask for this or confirm it.

Freed pages are gone from the pendant for good, so the app frees a page only when all of this holds:

- The page is saved in the database, the database has been flushed to the drive with `F_FULLFSYNC`, and the saved bytes, read back, match their hash.
- The copy arrived after the pendant had finished writing the page. A page that arrives empty or cannot be decoded has to arrive with the same bytes in two downloads.
- Every page from the pendant's oldest up to this one passes too. Freeing stops at the first page that did not arrive.
- The page is not the one being written or one of the 8 before it.
- The pendant has just said who it is and what it holds, in answer to this app's own requests.

If the pendant refuses, or what it reports afterwards does not fit what it was asked to free, the app frees nothing more until it is restarted and says the pendant's storage could not be cleared. Recordings keep being copied either way.

`PendantCommand.freeStorage` is the only command that removes anything. It can only be built from `VerifiedPages`, which only `PageStore` can make. Resetting the pendant, erasing all its storage, changing its firmware and turning on audio encryption are not in the code, and a test checks what is sent.

After a sync, this iPhone holds the only copy of a recording until it is backed up. Deleting the app deletes its recordings.

**Backed up** means your server has answered that it stored every page saved on this iPhone, each matching its hash. Freeing does not wait for the server: the rules above decide alone, with a server or without. Backing up deletes nothing, and the app cannot copy recordings back from the server.

Freeing has run on one real pendant, with firmware 1.1.20. In its first sync it freed 16,773 pages in 68 rounds, and every one was then found intact in the phone's database.

## Background sync

Once a pendant is connected, recordings keep moving to the phone with the app in the background.

- The pendant reports its status by itself now and then. When that shows a page finished since the last sync, the app asks the pendant who it is and what it holds, and copies the new pages. The download begins from the answers to those two requests, not from the report. Answers that leave out which request they answer are used only after the pendant has had 30 seconds to send ones that say.
- A download makes the pendant send everything it still holds, so after a sync its reports start the next one only after a wait: a minute, or ten times as long as the last sync took if that is longer. Opening the app and Sync now do not wait.
- While it is looking for the pendant, the app always has a link to it or a connect request waiting with iOS. It ends a link itself only when you stop it, or when pairing fails in a way only you can fix. A link that stops working is started again without being dropped. When the pendant comes back into range, iOS connects and wakes the app, or starts it again if it had ended it to free memory, and the sync follows.

Sync history, under the pendant on the main screen, lists every sync: when it started, what started it, whether the app was in the background, how many pages it copied and freed, and how it ended. A sync that was cut off because iOS ended the app is listed with the pages it had copied by then.

iOS does not start the app again for the pendant after someone swipes it away in the app switcher or turns Bluetooth off in Settings, or after a restart until the phone has been unlocked once. From iOS 26 the same goes for the Bluetooth button in Control Center and for Airplane Mode, unless an app uses AccessorySetupKit, which this one does not. Opening the app gets it going again. Apple's [TN3115](https://developer.apple.com/documentation/technotes/tn3115-bluetooth-state-restoration-app-relaunch-rules) has the rules.

On a real pendant and iPhone, background sync has run for a quarter of an hour with the phone locked: the pendant's reports started a sync every minute or two. A link that drops and comes back, and iOS starting the app again, have only run against the simulated pendant so far.

## Server

`docker compose up` starts the API, a worker that transcribes, a daily backup and Postgres. It listens only on the computer it runs on, never on your network.

It backs itself up every day and checks that each backup restores. `docs/backups.md` says how to put backups on another disk and how to put one back.

Its data is only as private as the disks it is on. `server/scripts/setup` says whether they are encrypted, and `docs/encryption.md` says how to encrypt them.

`docker compose down` stops it and keeps its data.

It runs the image built from `main`. To update it, back up first and then get the new files and the new image together:

```sh
docker compose exec backup openlimitless backup --now
git pull
docker compose pull
docker compose up --detach --wait
```

Speech is turned into text on this computer too, with [Whisper](https://github.com/SYSTRAN/faster-whisper). The first recording downloads the model from Hugging Face, about 500 MB. After that no audio or transcript leaves the computer, unless you choose a hosted model for summaries, as below. These lines in `.env` change what it uses, after another `docker compose up --detach --wait`:

- `OPENLIMITLESS_TRANSCRIBE_MODEL`: `small` unless you say otherwise. `tiny` and `base` are faster, `large-v3-turbo` hears better.
- `OPENLIMITLESS_TRANSCRIBE_COMPUTE_TYPE`: `int8` on the CPU unless you say otherwise. On a GPU, `float16`, or `float32` where the GPU has no `float16`.
- `OMP_NUM_THREADS`: how many CPU threads speech recognition uses, `1` unless you say otherwise. On a computer with cores to spare, more can be faster. On a busy one they wait for each other, and transcription can nearly stop.

To use an NVIDIA GPU, start it with `docker compose --file compose.yaml --file compose.gpu.yaml up --build --detach --wait`, which builds the image on that computer. `docs/gpu.md` says what it needs and how fast it is.

The server then works out who said what, on the same computer, and learns the voice of anyone you name. That needs two more models, 33 MB together. Names go through the server's API for now: the iPhone app does not show them yet. `docs/speakers.md` says how well it works and what is kept about a voice.

A model you choose can also give each recording a title, a summary and action items, and each day a recap. It is off until you set it up, and `docs/summaries.md` says how. **Nothing leaves your server unless you choose a hosted model, which is sent the words of your transcripts.** A local model, such as one in [Ollama](https://ollama.com), keeps them on your own computer.

A recording that could not be transcribed after 5 tries says why. `docker compose exec worker openlimitless retry-transcripts` tries those again, and the speaker labels that failed.

Search goes by meaning as well as by words, so "that talk about the teeth appointment" finds the recording where someone says to call the dentist. Recordings with every word you typed come first. A small model in the server's image does this on the CPU, in the API and in the worker, and takes about 0.4 GB of memory in each once it is used. After an update, the server goes through older recordings by itself.

### Connect a phone

A phone reaches the server over https, through Tailscale or your own proxy. `docs/private-access.md` says how to set up either one and put its address in `.env`. Then make a code:

```sh
docker compose exec api openlimitless pair
```

Scan the QR code it prints in the app, under Server, or with the iPhone's camera. The same link, address and code are there as text. A code works once, within 10 minutes. Making another one ends it, and so do 10 wrong tries.

```sh
docker compose exec api openlimitless devices list
docker compose exec api openlimitless devices revoke <id>
```

A revoked phone is refused from its next request on. What it backed up stays on the server.

A connected phone uploads after each sync, when the app opens and when the network returns. Home says where that stands, and so does each recording. iOS decides when uploads go on while the app is in the background, so they can take longer then.

## Layout

- `App/Pendant`: the SwiftUI app.
- `PendantKit/Sources/PendantKit`: Bluetooth, protocol, sync and storage. Also builds for macOS.
- `PendantKit/Sources/ServerKit`: the app's only client for the server, and the backup to it. Also builds for macOS.
- `PendantKit/Sources/PendantSimulator`: a simulated pendant. The iOS simulator has no Bluetooth, so the app uses this there.
- `server`: the server, in Python.
- `compose.yaml`: runs the server from the published image. `compose.build.yaml` builds it from this checkout instead, and `compose.gpu.yaml` builds it for an NVIDIA GPU.
- `docs`: how to reach the server, back it up, encrypt its disks, run it on a GPU, have it write summaries and tell speakers apart. `docs/api` is its API, with examples.
- `scripts/journey`: the app and the server tested together.
- `DESIGN.md`, `design`: how the app looks and why.

Pages are stored exactly as the pendant sent them, in SQLite. Recordings are worked out from the pages each time.

## Test

```sh
swift test --package-path PendantKit
xcodebuild test -project Pendant.xcodeproj -scheme Pendant -destination 'platform=iOS Simulator,name=iPhone 17 Pro'
server/scripts/test
scripts/journey
```

The last two need [uv](https://docs.astral.sh/uv/) and Docker. `scripts/journey` starts a server and an iPhone simulator of its own, takes the app from pairing to a word in a transcript, and compares every page on the phone with the server's.

To run the server from your checkout:

```sh
docker compose --file compose.yaml --file compose.build.yaml up --build --detach --wait
```

`AGENTS.md` has the rules for contributing.

## Run on an iPhone

1. In Xcode > Settings > Accounts, add your Apple Account.
2. Create `Local.xcconfig` next to `Pendant.xcodeproj` with the line `DEVELOPMENT_TEAM = <your team ID>`, then open the project. Or choose your team under Signing & Capabilities. Change the bundle identifier if Xcode says it is taken.
3. Connect the iPhone and turn on Settings > Privacy & Security > Developer Mode.
4. Choose the iPhone as the destination and run.

With a free Apple Account the app stops opening after 7 days and has to be run from Xcode again.

The pendant pairs with one device at a time. If it is still paired to another one, the app says it didn't pair. Unplug it from USB before connecting: it may not be discoverable while charging.

### Moving a pendant from another phone

This worked on a real pendant with firmware 1.1.20 and left its stored pages in place:

1. Connect the pendant to a computer over USB and open its serial console at 115200 baud.
2. Type `ble unpair` and wait for `Unpaired BLE devices`. Type nothing else: the same console can erase the pendant.
3. On the iPhone, forget Pendant in Settings > Bluetooth if it is listed, then turn Bluetooth off and on.
4. Unplug the pendant and connect from the app.

## License

MIT. See `LICENSE`, and `THIRD_PARTY_NOTICES.md` for work this builds on.
