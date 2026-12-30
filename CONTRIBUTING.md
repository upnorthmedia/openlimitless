# Contributing

Wordfob is an iPhone app, a Swift package it is built on, a server in Python and a web app in TypeScript. [ROADMAP.md](ROADMAP.md) says what works and what comes next. [docs/setup.md](docs/setup.md) sets it up to use.

## Layout

| Path | What it is |
| --- | --- |
| `App/Pendant` | The SwiftUI app |
| `App/PendantWidget` | The widget, which shows what the app writes for it |
| `App/PendantUITests` | The app's tests in the iOS simulator |
| `PendantKit/Sources/PendantKit` | Bluetooth, protocol, sync and storage. Also builds for macOS |
| `PendantKit/Sources/PendantSimulator` | A simulated pendant. The iOS simulator has no Bluetooth, so the app uses this there |
| `PendantKit/Sources/SampleRecordings` | The sample recordings: their audio, a store of their own and a server's answers from inside the app |
| `PendantKit/Sources/ServerKit` | The app's only client for the server, and the backup to it |
| `server/src/wordfob` | The server: `routes/` for the API, `jobs/` for the worker, `commands/` for the `wordfob` command, `migrations/` for the database |
| `web` | The web app. The server's image includes it, and [web/README.md](web/README.md) says how to work on it |
| `compose.yaml` | Runs the server from the published image. `compose.build.yaml` builds it from your checkout. `compose.vulkan.yaml` and `compose.gpu.yaml` are for an NVIDIA GPU |
| `docs/api` | The API's one description, `openapi.yaml`, its examples and the reference built from it |
| `contracts` | Cases that both the Swift and the Python tests read |
| `scripts` | `journey` tests the app and server together, `simulator-line` gives simulator runs their turn, `api-reference` builds the API reference, `move-recordings` moves an iPhone's recordings from one app to another, `release` sends a version to TestFlight, `rename-to-wordfob` renames what a branch from before the project was called Wordfob still has |
| `DESIGN.md`, `design` | How the app looks and why, with the design tokens |

Pages are stored exactly as the pendant sent them, in SQLite on the phone and Postgres on the server. Recordings are worked out from the pages each time.

Routes, jobs and commands are found by module name, so adding one edits no list. Each package's `__init__.py` says what a module needs.

## What you need

- For the app and the Swift package: a Mac with Xcode. The tests run on an iPhone 17 Pro simulator, so no iPhone and no pendant are needed.
- For the server: [uv](https://docs.astral.sh/uv/) and [Docker](https://docs.docker.com/get-started/get-docker/). uv gets Python 3.13 for you.
- For the web app: what the server needs, Node 24 and [pnpm](https://pnpm.io).

None of them needs any local configuration to run the tests. `Local.xcconfig` (your signing team) and `.env` (your server's settings) are ignored by git. Never commit either one, or a team ID, password, token, private address or a path from your own computer.

## Run the server from your checkout

```sh
docker compose --file compose.yaml --file compose.build.yaml up --build --detach --wait
```

Plain `docker compose up` runs the published image, not your code.

## Tests

| Command | What it covers | Needs |
| --- | --- | --- |
| `swift test --package-path PendantKit` | Protocol, sync, storage, freeing and the server client, against the simulated pendant | Mac |
| `scripts/simulator-line 30 xcodebuild test -project Pendant.xcodeproj -scheme Pendant -destination 'platform=iOS Simulator,name=iPhone 17 Pro'` | The app's screens in the simulator | Mac |
| `server/scripts/test` | Lint, format and the server's tests, against a real Postgres it starts itself | uv, Docker |
| `web/scripts/test` | The web app in Chromium, Firefox and WebKit, against a real server it starts itself | uv, Docker, Node, pnpm |
| `scripts/journey` | The app against a server built from your checkout: pair, back up, transcript, search, then every page compared | Mac, uv, Docker |

The first run of each downloads and builds what it needs, so it takes longer. The server's tests and the journey start containers under random names and ports, so two checkouts can run them at once. `scripts/simulator-line` lets one run at a time use the simulator, with one simulator, and the journey goes through it by itself. The number is the most minutes the run may take, and it is stopped then. If your computer makes heavy runs wait for memory, reserve it inside the line, as `scripts/simulator-line --help` shows.

The app's tests and the journey set the simulator's volume to 0 while they run, and put it back afterwards, so nobody hears the recordings they play.

To run part of one:

```sh
server/scripts/test tests/test_queue.py
web/scripts/test -k firefox
swift test --package-path PendantKit --filter FreeingTests
scripts/simulator-line 10 xcodebuild test -project Pendant.xcodeproj -scheme Pendant -destination 'platform=iOS Simulator,name=iPhone 17 Pro' -only-testing:PendantUITests/ServerUITests
```

`server/scripts/test` and `web/scripts/test` pass their arguments to pytest. `cd server && uv run ruff format .` fixes the server's format, and `pnpm format` in `web` the web app's.

Recordings are private. They are never fixtures, examples or attachments. Tests use computer-generated speech, from the simulated pendant and in `server/tests/fixtures`, and the captured pages in `PendantKit/Tests/PendantKitTests/Fixtures`. The sample recordings in the app are computer-generated too.

On search changes and before release, also [measure recording and playback matches](server/tests/search_benchmark/README.md) on three years of invented conversations. The small search regressions run with `server/scripts/test`.

On changes to an engine or the sound it gets, and before release, [check how accurate the transcripts are](docs/accuracy.md) with `server/scripts/accuracy`. It takes 25 to 50 minutes and is not run on GitHub.

On changes to what titles, summaries, action items or recaps are made from, [check how good the recaps are](docs/recaps.md) with `server/scripts/recaps`: on made-up recordings, and on a private copy of your own days before the new version goes on your server. It needs a model on your own computer and is not run on GitHub. Real words stay in its private folder.

## Change the API

`docs/api/openapi.yaml` changes in the same pull request as the behavior it describes. The server's tests refuse a route it does not describe and an example that does not fit it. Then rebuild the reference and commit it:

```sh
scripts/api-reference
```

## Freeing safety rules

The pendant holds about 35 hours of audio and stops recording when full, so the app frees pages it has copied, without asking. **A page the pendant has freed is gone for good.** No app, server or backup can get it back.

[Safety in the README](README.md#safety) says exactly when a page may be freed, and every rule there holds in every change. In the code:

- `PendantCommand.freeStorage` is the only command that removes anything. It can be built only from `VerifiedPages`, and only `PageStore` can make those.
- A page is freed only when its saved bytes have been flushed to the drive, read back through a second connection and matched to their hash.
- The copy arrived after the pendant had finished writing the page. One that is empty or cannot be read has to arrive the same way twice.
- Freeing starts at the pendant's oldest page and stops at the first page that fails. The page being written and the 8 before it are never freed.
- It happens only after the pendant has answered this app's own requests, and stops until a restart if the answers do not fit.
- Resetting the pendant, erasing its storage, changing its firmware and turning on encryption stay out of the code.

**Why they may not be weakened.** A mistake here destroys someone's recordings, and nobody finds out until they look for one. A test cannot prove that a looser rule is safe: most of them run against a simulated pendant, and freeing has run on one real pendant with one firmware. So the rules only get stricter.

In practice:

- Only a change about freeing edits `PageStore.swift`, `PendantCommand.swift` or the freeing rounds in `PendantSession.swift`.
- The tests in `FreeingTests.swift` are not loosened to make a change pass.
- Nobody removes a rule from the README's Safety section.
- A page leaves the phone only through `PageStore.eraseDue`, by the rules in [Erasing what you deleted](README.md#erasing-what-you-deleted). `DeletionTests.swift` has a case for each.
- An older app may not open pages that a newer one saved. A change to their tables raises `PageSchema.version`.

## Server rules

- What was said goes to a language model only through `llm.py`. With the local provider that connects to private addresses only, and the key is in the server's environment and nowhere else.
- Nothing is published on any address but `127.0.0.1`, and Postgres is not published at all.
- Every table that holds someone's data has `owner_id NOT NULL`, and every query filters by it. A reference to another record carries the owner, as in the first migration, so Postgres refuses a mix-up.
- A new migration gets its number when you start on it, one that no open pull request holds, and keeps it whatever merges first. Never edit a merged one: databases that have run it will not run it again.
- A job handler has to be safe to repeat. A failed job is tried again, and a job whose worker died goes to another.

[AGENTS.md](AGENTS.md) has more on how jobs run.

## Pull requests

Before you open one, run the tests above for what you touched. Run the journey when the app, `ServerKit` or the server changes.

On GitHub:

- [Test](.github/workflows/test.yml) runs the server's and the web app's tests on Linux when either changes, and the Swift package's tests on macOS when the package changes.
- [Docs](.github/workflows/docs.yml) fails when `docs/api/reference.md` does not match `openapi.yaml`.
- [Image](.github/workflows/image.yml) runs after a merge that changes the server or the web app, and publishes the server's image once it has started on Intel and ARM.

**The simulator tests and the journey do not run there.** Run them yourself and say in the pull request what you ran and what you saw. For a change people can see, add screenshots.

When splitting simulator checks across GitHub's Macs, leave room for the Swift package. Five long jobs at once have kept it waiting more than half an hour. Set `strategy.max-parallel: 4` at most on a temporary Mac matrix, and use fewer if other simulator jobs are running. This queues the remaining jobs without dropping any tests. Changing the macOS version does not give the job a separate [Mac limit](https://docs.github.com/en/actions/reference/limits).

The subject of a commit is a plain sentence in the imperative, with a capital and no period, prefix or scope, such as `Free pendant storage once pages are verified on disk`. The body says why, wrapped at 72 columns. Pull requests are squashed, so the title follows the same style. No em dashes, and no credit lines for tools.

When a change settles a note in `todo.md`, remove the note in that change. When it completes an item in `ROADMAP.md`, tick it.
