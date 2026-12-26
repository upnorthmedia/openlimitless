# OpenLimitless

Keep using a Limitless Pendant without Limitless.

- An iPhone app moves recordings off the pendant over Bluetooth, stores them on the phone and plays them back. It works on its own.
- A server you run yourself backs the recordings up, turns the speech into text and lets you search it from the app or a browser. It is optional.

Neither needs an account, and your recordings stay on your own devices. Their words leave them only if you choose a hosted model to write summaries and answer questions, or let a tool such as Claude read them, and their audio only if you choose to keep it in a bucket somewhere else. `ROADMAP.md` says what works and what comes next.

This is an independent project. It is not affiliated with or endorsed by Limitless or Meta. It has been tried on one pendant, with firmware 1.1.20.

## Quick start

First put the app on your iPhone, which takes a Mac with Xcode: [the steps](docs/setup.md#1-put-the-app-on-your-iphone).

Then start the server on a Mac or Linux computer with [Docker](https://docs.docker.com/get-started/get-docker/) that stays on:

```sh
git clone https://github.com/upnorthmedia/openlimitless.git
cd openlimitless
server/scripts/setup
docker compose up --detach --wait
```

The iPhone reaches it over a private https address. If you use Tailscale, `server/scripts/setup` finds the address itself, and `tailscale serve --bg 8080` turns it on. [Reach your server privately](docs/private-access.md) covers that and your own HTTPS proxy. Then connect the phone:

```sh
docker compose exec api openlimitless pair
```

In the app, open Settings, tap Not connected under Server, then Scan QR code. From then on it backs up by itself, and transcripts appear as the server finishes them.

To browse, play and search recordings on a computer, open the same address in Safari, Chrome or Firefox and sign in with a new code from that command. [More on that](docs/setup.md#use-it-in-a-browser).

To see the phones and browsers that are connected, or to shut one out:

```sh
docker compose exec api openlimitless devices list
docker compose exec api openlimitless devices revoke <id>
```

Your recordings on the server are only as private as the disks they are on. `server/scripts/setup` says whether those are encrypted, and [Encrypt the disks](docs/encryption.md) says how to encrypt them. It also makes a [recovery key](docs/backups.md#lock-backups-with-a-recovery-key) that locks each backup, so that nobody without the key can read one.

[Set up OpenLimitless](docs/setup.md) goes through all of it, with backups, upgrading and troubleshooting.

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

## Documentation

- [Set up OpenLimitless](docs/setup.md): the app, the server, private access, pairing, backups, upgrading and troubleshooting.
- [Notes for Apple's app review](docs/app-review.md), who tries the app with its sample recordings.
- [The server's API](docs/api/README.md), with its [reference](docs/api/reference.md).
- [Engines and vocabulary](docs/transcription.md): what turns speech into text, and the names it should know.
- [How accurate the transcripts are](docs/accuracy.md): both engines on hours of public speech, and the check that keeps them from getting worse.
- [Speakers](docs/speakers.md): who said what, and the names you give them.
- [Claude and other tools](docs/mcp.md): let them search your recordings and read them.
- [Export](docs/export.md): take your recordings out, as files other programs open.
- [More workers, or audio in a bucket](docs/scaling.md): two optional ways to grow the server.
- [Contributing](CONTRIBUTING.md): the layout, the tests and the rules a change has to keep.
- [Roadmap](ROADMAP.md) and [design](DESIGN.md).

## License

MIT. See `LICENSE`, and `THIRD_PARTY_NOTICES.md` for work this builds on.
