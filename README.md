<img src="design/logo/app-icon.svg" alt="" width="72">

# Wordfob

Keep using a Limitless Pendant without Limitless.

Wordfob is an iPhone app. It moves the recordings off your pendant over Bluetooth, stores them on the phone and plays them back. It works on its own.

Add a server that you run yourself, and it backs the recordings up and turns the speech into text. You can then read, search and ask about them, on the iPhone or in a browser. The server is optional.

**You can't download Wordfob yet.** It is not in the App Store, and there is no public TestFlight. For now you put it on your iPhone from a Mac with Xcode.

This is an independent project. It is not affiliated with or endorsed by Limitless or Meta. It has been tried on one pendant, with firmware 1.1.20.

<img src="docs/images/iphone.webp" alt="Two iPhone screens. The first opens with today, its hours and its recap, then what is left to do and the recordings with who spoke. The second shows one recording's summary and what is left to do from it, and the player at the foot." width="560">

*Wordfob with made-up recordings.*

## What works today

**With the iPhone app alone**

- Recordings come over from the pendant by themselves, also while the app is in the background.
- Once a recording is [proven to be saved](#safety) on the phone, the app frees its space on the pendant.
- You can play recordings and share them as files.
- **Delete** one or several, and put them back for 30 days. After that the app [erases them](#erasing-what-you-deleted) from the phone, and from your server if you have one.
- If you turn them on, alerts tell you when the pendant is nearly full or nothing was synced for a day, and a lock hides the app until you unlock it with Face ID.
- Siri can sync and play the latest recording, and a widget shows the battery and the last sync.

**With your own server**

- **Backup.** The app sends every saved page to the server, which checks each one. The server backs its database up once a day, tries every backup, and can [lock them with a key](docs/backups.md#lock-backups-with-a-recovery-key). The widget shows whether everything is backed up, and an alert can tell you when the backup fails.
- **Transcripts.** Tap a word to hear it, and [correct](docs/transcription.md#correct-what-was-heard) one that is wrong. You choose between [four engines](docs/transcription.md), which all run on your server, and can list the names they should know.
- **Speakers.** The server works out [who said what](docs/speakers.md). You name people on the iPhone or in the browser.
- **Search** by words and by meaning, also through Siri.
- **Titles, summaries, chapters in long recordings, action items, a recap of each day and answers to your questions**, once you [choose a language model](docs/summaries.md). An answer links to the second it was said. The iPhone app can add an action item to Apple's Reminders, with a link back to that second.
- **A web app** for Safari, Chrome and Firefox. Its Server page manages devices, tools and backups, shows what takes up storage, and tries failed work again.
- **Claude and other tools** can [search and read](docs/mcp.md) your recordings if you let them. They can change nothing.
- **Export** of [everything, or of some days](docs/export.md).

<img src="docs/images/web.webp" alt="The web app. Recordings are listed by day on the left. On the right is one recording, with its player, summary, chapters, action items and transcript." width="760">

*The web app with made-up recordings.*

**Transcripts have mistakes.** We test the engines on public recordings that are hard on purpose, such as dinner parties and meetings where people talk at once. The default, Cohere Transcribe 2 Nano, got 22 to 24 of every 100 words wrong there. Whisper `small`, the default until December 2026, got 31, and Parakeet 25 to 28. One person speaking near the microphone comes out much better. None of these recordings came from a pendant, and all are in English. [How this is measured](docs/accuracy.md).

## Where your recordings go

Neither the app nor the server needs an account, and your recordings stay on your own devices. Their words leave them only if you choose a hosted model to write summaries and answer questions, or let a tool such as Claude read them, and their audio only if you choose to keep it in a bucket somewhere else. An action item you add to Reminders goes to Apple if your Reminders sync with iCloud.

The pendant records everyone near it, not only you. The app says so before you connect one, and asks before your first question goes to a hosted model. [Privacy](docs/privacy.md) has all of it.

## What comes next

Next is a version of Wordfob that anyone can install:

1. Sample recordings, so that you can try the app without a pendant or a server.
2. TestFlight for more people, then the App Store.

These are planned too:

- Keeping audio only as long as you choose, and deleting in the web app.

The [roadmap](ROADMAP.md) has the whole list.

## Quick start

First put the app on your iPhone, with iOS 18 or later. That takes a Mac with Xcode: [the steps](docs/setup.md#1-put-the-app-on-your-iphone).

Then start the server on a Mac or Linux computer with [Docker](https://docs.docker.com/get-started/get-docker/) that stays on:

```sh
git clone https://github.com/upnorthmedia/wordfob.git
cd wordfob
server/scripts/setup
docker compose up --detach --wait
```

Keep the `.env` that setup writes. It has your settings and the name under which Docker finds the server's storage, so without it a renamed folder [starts empty](docs/setup.md#the-server-is-empty).

Until the end of December 2026 this project was called OpenLimitless. [A server from then](docs/setup.md#if-your-server-was-called-openlimitless) keeps its recordings, settings and backups when you upgrade it.

The iPhone reaches it over a private https address. If you use Tailscale, `server/scripts/setup` finds the address itself, and `tailscale serve --bg 8080` turns it on. [Reach your server privately](docs/private-access.md) covers that and your own HTTPS proxy. Then connect the phone:

```sh
docker compose exec api wordfob pair
```

In the app, open Settings, tap Not connected under Server, then Scan QR code. From then on it backs up by itself, and transcripts appear as the server finishes them.

To browse, play and search recordings on a computer, open the same address in Safari, Chrome or Firefox and sign in with a new code from that command. [More on that](docs/setup.md#use-it-in-a-browser).

The web app's **Server** page shows the phones and browsers that are connected and can shut one out. It also shows storage, backups and failed work, and makes codes for new devices. From the command line:

```sh
docker compose exec api wordfob devices list
docker compose exec api wordfob devices revoke <id>
```

Your recordings on the server are only as private as the disks they are on. `server/scripts/setup` says whether those are encrypted, and [Encrypt the disks](docs/encryption.md) says how to encrypt them. It also makes a [recovery key](docs/backups.md#lock-backups-with-a-recovery-key) that locks each backup, so that nobody without the key can read one.

[The setup guide](docs/setup.md) goes through all of it, with backups, upgrading and troubleshooting.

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

### Erasing what you deleted

A recording you delete is hidden at once and stays on the phone for now. The app erases a page from the phone only when all of this holds:

- Somebody deleted a recording that the page is part of. The deletion names its pages, and a page outside of them is never touched. Nothing else erases pages.
- Its time is up: 30 days have passed since they deleted it, or somebody chose **Delete now** or did the same on your server. Until then it can be put back.
- The pendant no longer needs the phone's copy. In answer to this app's own requests, it has said that its oldest page is a later one, or that its storage is a new one. While the pendant may still have the page, the phone keeps it, hidden, because freeing needs that proven copy.
- If the pendant doesn't come back, the wait ends 30 days after the recording's time was up, or 30 days after the pendant last answered if that is later. An iPhone that first hears of a deletion when its time is already up counts from when it heard.
- What was made from the page is gone first: the transcript on this phone, its title and recaps, its sound, any file made to share it, any upload that is still waiting and any file that an interrupted upload left behind. Erasing waits while the share sheet still offers one of those files.

Then the app looks again, and counts the recording as erased only when nothing of it is left. The app keeps the list of what was deleted, without words or audio, and sends it to your server when that answers.

Deleting changes none of the rules for freeing. If the pendant still has a page of a deleted recording, the page is copied, stays hidden and is proven like any other before the pendant is told to free it. Then it is erased too.

A backup of the iPhone from before still has the recording. After you restore one, your server's list removes it again at the next contact. Without a server it stays, until you delete it again.

## Documentation

- [Setup](docs/setup.md): the app, the server, private access, pairing, backups, upgrading and troubleshooting.
- [Help](docs/support.md): how to reach us, and what to try first.
- [Wordfob in the App Store](docs/app-store/README.md): its page there, and the [notes for Apple's app review](docs/app-review.md), who tries the app with its sample recordings.
- [The server's API](docs/api/README.md), with its [reference](docs/api/reference.md).
- [Engines and vocabulary](docs/transcription.md): what turns speech into text, and the names it should know.
- [How accurate the transcripts are](docs/accuracy.md): the engines on hours of public speech, and the check that keeps them from getting worse.
- [How good the recaps are](docs/recaps.md): trying a new version on made-up recordings and on a private copy of your own days.
- [Speakers](docs/speakers.md): who said what, and the names you give them.
- [Claude and other tools](docs/mcp.md): let them search your recordings and read them.
- [Privacy](docs/privacy.md): what is recorded, where it is kept and who gets it.
- [Export](docs/export.md): take your recordings out, as files other programs open.
- [More workers, or audio in a bucket](docs/scaling.md): two optional ways to grow the server.
- [Contributing](CONTRIBUTING.md): the layout, the tests and the rules a change has to keep.
- [Roadmap](ROADMAP.md) and [design](DESIGN.md).

## License

MIT. See `LICENSE`, and `THIRD_PARTY_NOTICES.md` for work this builds on.
