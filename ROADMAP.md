# Roadmap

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
- [ ] Admin page for devices, storage, jobs and backups. *Admin page*
- [x] Speaker labels and named people on the server and in its API. *Speaker labels*
- [x] Speakers and their names in the web app. *Speaker labels*
- [ ] Speakers and their names in the iPhone app. *Speaker labels*
- [x] Custom vocabulary, and a choice of two local engines. *Vocabulary and engines*
- [x] A repeatable check of how accurate the transcripts are. *Accuracy check*
- [ ] A cloud engine, for whoever wants one. The server can take it, but none is built.
- [x] Titles, summaries, action items and a daily recap on the server and in the web app. *Summaries and recap*
- [ ] Titles, summaries, action items and the daily recap in the iPhone app. *Summaries and recap*
- [x] Choice of model: local for privacy, or your own API key. *Summaries and recap*
- [x] Search by meaning with pgvector, combined with keywords. *Search by meaning*
- [x] Ask your recordings, with links to the exact moment. *Ask recordings*
- [x] MCP server, so Claude and other tools can search them. *MCP server*
- [x] More workers, plus optional S3-compatible audio storage. *Workers and S3*
- [x] Sample recordings, to try the app without a pendant or a server. *Sample recordings*
- [ ] Alerts, widgets, Siri shortcuts and Face ID lock. *iPhone extras*
- [x] Setup, contributor and API docs. *Docs*
- [x] Export from the iPhone and the server. *Export*
- [ ] Delete and retention rules across phone and server. *Data rules plan*
- [x] Encrypted storage. *Data rules plan*
- [x] Safe upgrades. *Data rules plan*
- [x] Original name for the iPhone app before an App Store launch: Wordfob. *Launch plan*
- [ ] The same name for the server and the project. *Launch plan*
- [ ] Privacy policy and recording-consent guidance. *Launch plan*
- [ ] Apple Developer account, then TestFlight and the App Store. *Launch plan*

Three more parts come from `todo.md`: *Force-quit relaunch* keeps syncing after the app is swiped away, *Short recording fix* removes the wrongly dated recording under a second long, and *Stuck page plan* decides what to do when the pendant never delivers a page.

Health checks came forward into Server foundation, and silence skipping into Recordings, transcripts and search.

## Not planned

- A hosted version, unless there is demand.
- A Mac app. There is none in this repository: the web app is the desktop answer.

## Decisions

- **Pages live in Postgres, audio on disk.** Pages are the source of truth, stored exactly as the pendant sent them. Playable audio is made from them and can be made again, so one database backup covers everything.
- **"Backed up" means the server holds identical bytes.** The phone uploads its saved pages keyed by their SHA-256.
- **A restore changes the server's `restore_id`.** Every phone then checks its pages again instead of trusting an old answer.
- **Freeing the pendant does not wait for the server.** The phone's own proof stays the only condition, so a server that is away can never fill the pendant.
