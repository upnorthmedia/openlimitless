# Wordfob's roadmap

Pendant → iPhone (saves and syncs) → your server (stores, transcribes, searches) → iPhone and web app

The app keeps working with no server. The server is optional, and you run it yourself.

The work is split into parts, each one pull request that is useful by itself. A part ticks its items here when it merges.

## First version

**Server**

- [x] One-command setup: `docker compose up` starts the API, a background worker and Postgres. *Server foundation*
- [x] Upload API that is safe to retry and checks every page by its hash. *Server sign-in and upload*
- [x] Sign-in: scan a QR code from the server to connect a phone. *iPhone pairing; Server sign-in and upload*
- [x] Job queue in Postgres, so there is no Redis to run. *Server foundation*

**Data and search**

- [x] Postgres for pages, recordings, transcripts, people and jobs, with audio kept as files on disk. *Server foundation; Recordings, transcripts and search*
- [x] An owner on every record from day one. *Server foundation*
- [x] Keyword search. *Recordings, transcripts and search*

**Transcription**

- [x] Whisper-family transcription on the server, on the CPU or a GPU. *Recordings, transcripts and search; GPU proof*
- [x] Word timestamps, so you can tap a word to hear it. *Recordings, transcripts and search; iPhone transcripts and search*

**iPhone app**

- [x] Background sync from the pendant. *Background sync*
- [x] Syncing that goes on after the app is swiped away. *Force-quit relaunch*
- [x] Automatic upload, with a clear backed-up status. *iPhone backup*
- [x] Transcripts and search. *iPhone transcripts and search*

**Design**

- [x] `DESIGN.md`: voice, colors, type, spacing, components and accessibility, shared by iPhone and web. *Design reference*

**Security and operations**

- [x] Private by default: reached over Tailscale or your own HTTPS proxy, never an open port. *Private access and backups*
- [x] Automatic backups, with a tested restore. *Private access and backups*

**Open source**

- [x] Automated tests and published Docker images. *Server foundation; End-to-end proof*

### Parts of the first version

| Part | Starts after |
| --- | --- |
| Server foundation | |
| iPhone pairing | |
| Background sync | |
| Design reference | |
| Server sign-in and upload | Server foundation |
| Recordings, transcripts and search | Server foundation |
| Private access and backups | Server foundation |
| iPhone backup | iPhone pairing |
| iPhone transcripts and search | iPhone pairing |
| GPU proof | Recordings, transcripts and search |
| End-to-end proof | Every part above except Background sync and GPU proof |

After End-to-end proof and Background sync, the first version is tried with a real pendant and iPhone.

## Later

These start after End-to-end proof, except Stuck page plan, which starts after Background sync.

- [x] Timeline, playback and search in any browser. *Web app*
- [x] Admin page for devices, storage, jobs and backups. *Admin page*
- [x] Speaker labels and named people on the server and in its API. *Speaker labels*
- [x] Speakers and their names in the web app. *Speaker labels*
- [x] Speakers and their names in the iPhone app. *Speaker labels*
- [x] A speaker's name taken off or corrected on single lines, in the web app and in the iPhone app. *Speaker labels*
- [x] Custom vocabulary, and a choice of local engines. *Vocabulary and engines*
- [x] A repeatable check of how accurate the transcripts are. *Accuracy check*
- [x] A check of the engines on one page you read aloud, on your own server. *Own voice check*
- [x] Correct a wrong line or title in the web app and the iPhone app, and keep it through a new transcript. *Corrections*
- [x] Names from the word list spelled right after an engine that cannot read a list. *Names step*
- [ ] A cloud engine, for whoever wants one. The server can take it, but none is built.
- [x] Titles, summaries, action items and a daily recap on the server, in the web app and in the iPhone app. *Summaries and recap*
- [x] An action item to Apple's Reminders in one tap, with a link back to the moment. *Reminders*
- [x] Chapters in long recordings, in the web app and in the iPhone app. *Chapters*
- [x] Choice of model: local for privacy, or your own API key. *Summaries and recap*
- [x] Search by meaning with pgvector, combined with keywords. *Search by meaning*
- [x] Ask your recordings, with links to the exact moment. *Ask recordings*
- [x] MCP server, so Claude and other tools can search them. *MCP server*
- [x] More workers, plus optional S3-compatible audio storage. *Workers and S3*
- [x] Sample recordings, to try the app without a pendant or a server. *Sample recordings*
- [x] Recordings without words left out of the list, with a switch to show them. *Recordings without words*
- [x] Alerts, widgets, Siri shortcuts and Face ID lock. *iPhone extras*
- [x] Setup, contributor and API docs. *Docs*
- [x] Export from the iPhone and the server. *Export*
- [ ] Delete and retention rules across phone and server. *Data rules plan*
- [x] Encrypted storage. *Data rules plan*
- [x] Safe upgrades. *Data rules plan*
- [x] A third local engine, the default because it makes fewer mistakes. *Better transcripts*
- [x] A fourth, which hears people who talk at once and tells them apart. *Conversation model*
- [ ] Say when the pendant never delivers a page, and let you skip it. *Stuck page plan*

### To the App Store

[Wordfob 1.0](https://apps.apple.com/app/wordfob/id6852447951) came out on December 31, 2026. Its TestFlight is not public: Apple has approved it for people outside the project, and nobody has been invited.

- [x] Original name for the iPhone app: Wordfob. *Launch plan*
- [x] Apple Developer account. *Launch plan*
- [x] Moving an iPhone's recordings from the app's old name, Pendant, to Wordfob. *Phone move*
- [x] Sample recordings, to try the app without a pendant or a server. *Launch plan*
- [x] Say in the app what is recorded and where the words go, and ask before the first question goes to a hosted model. *Launch plan*
- [x] The name Wordfob for the server, its commands and the project, without a running server losing anything. *Launch plan*
- [x] Privacy policy and recording-consent guidance. *Launch plan*
- [x] The App Store. *Launch plan*
- [ ] TestFlight for people outside the project. *Launch plan*

Two more parts came from `todo.md` and are done: *Force-quit relaunch* keeps syncing after the app is swiped away, and *Short recording fix* removed the wrongly dated recording under a second long.

Health checks came forward into Server foundation, and silence skipping into Recordings, transcripts and search.

## Not planned

- A hosted version, unless there is demand.
- A Mac app. There is none in this repository: the web app is the desktop answer.

## Decisions

- **Pages live in Postgres, audio on disk.** Pages are the source of truth, stored exactly as the pendant sent them. Playable audio is made from them and can be made again, so one database backup covers everything.
- **"Backed up" means the server holds identical bytes.** The phone uploads its saved pages keyed by their SHA-256.
- **A restore changes the server's `restore_id`.** Every phone then checks its pages again instead of trusting an old answer.
- **Freeing the pendant does not wait for the server.** The phone's own proof stays the only condition, so a server that is away can never fill the pendant.
