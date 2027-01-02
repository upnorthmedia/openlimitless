# Working on Wordfob

What to build is in `ROADMAP.md`. How to build it is here.

## Gate

Run what your change touches before opening a pull request:

```sh
swift test --package-path PendantKit
scripts/simulator-line 30 xcodebuild test -project Pendant.xcodeproj -scheme Pendant -destination 'platform=iOS Simulator,name=iPhone 17 Pro'
server/scripts/test
web/scripts/test
scripts/journey
```

`scripts/journey` drives the app against a server built from your checkout, in a simulator of its own. Run it when the app, `ServerKit` or the server changes. It takes about 3 minutes and needs uv and Docker too.

Every run that uses a simulator on a Mac goes through `scripts/simulator-line <minutes> <command>`, with the most minutes it may take. It starts the command when its turn comes: one at a time, short ones first, and one that has waited 30 minutes before all that came later. It stops the command when those minutes are up. A turn has one simulator, since each takes gigabytes of the Mac's memory: the line turns off xcodebuild's parallel testing, and stops a command that boots a second simulator some other way, such as a script that starts several. `scripts/journey` does this by itself, for 15 minutes. For several steps in one turn, give it a script that boots its simulator and shuts it down at the end. A waiting run says what it waits for, so nobody hands out turns.

If your computer makes heavy runs wait for memory, the line goes outside and the wait inside: `scripts/simulator-line <minutes> <reserving command> --memory-mib <number> -- <command>`. It gives the turn back when the memory is not there within a minute. The other way round, a run holds memory while it waits for the simulator.

`server/scripts/test` needs [uv](https://docs.astral.sh/uv/) and Docker. It checks lint and format, then runs the tests; arguments go to pytest, such as `server/scripts/test tests/test_queue.py`. `cd server && uv run ruff format .` fixes the format.

`web/scripts/test` also needs Node 24 and [pnpm](https://pnpm.io). It checks and builds the web app, then uses it in Chromium, Firefox and WebKit against a real server. Run it when `web/`, `design/` or an answer the web app reads changes; arguments go to pytest here too, such as `web/scripts/test -k firefox`. `pnpm format` in `web/` fixes the format.

`server/scripts/accuracy` measures the transcripts on hours of public speech and fails when they got worse. Run it before a release and with every change to an engine, the silence filter, the word list or the sound an engine gets. It takes 25 to 50 minutes on our own computers and never runs in GitHub Actions. `docs/accuracy.md` says what it needs and when a new baseline may be saved.

`server/scripts/recaps` checks titles, summaries, action items and recaps, with the model on your own computer. Run it with every change to what they are made from, and `server/scripts/recaps --live` on a private copy of the owner's days before the new version goes on their server. It never runs in GitHub Actions. `docs/recaps.md` says how to read it.

The app's simulator tests also run on a Mac at Avrea. A finished version's whole suite runs there, not on your own Mac, where one simulator would be taken for well over an hour. While you work, run only the tests your change touches, by adding `-only-testing:PendantUITests/<class>` to the `xcodebuild test` line above.

A change that is reviewed before it may be pushed asks for this run early, as soon as its version is finished: ask whoever decides whether that version may go on a temporary `tmp/` branch before the review ends, and delete the branch after the run.

Push your branch, then start the [Simulator](.github/workflows/simulator.yml) workflow on it:

```sh
gh workflow run simulator.yml --ref <branch>
```

That runs the whole suite in three parts side by side, each with its own build and result file. From the test times of one run with 86 tests, expect about 13 minutes and $2.80. Parts 1 and 2 name their test classes in the workflow, and part 3 runs every other class. Run it once for each finished version, not after every edit, and do not repeat it once a result is clear. Avrea minutes cost money, and the spending is capped.

`-f tests="ServerUITests LayoutUITests"` runs only those classes or tests, as one job, and `-f rounds=10` repeats each one. For long repeats, name one of GitHub's own Macs with `-f runner=macos-26`, which is free. The whole suite runs there in the same three parts, which took 50, 54 and 71 minutes in one run with 112 tests. They can wait for a free Mac too, so that run ended 2 hours after it started. `scripts/journey` runs on neither, because it needs Docker, so run it on a Mac that has Docker.

CI runs the server and web app tests on Linux and the Swift package tests on macOS, on pull requests and on pushes to `main`, and only for the paths a change touches. It also checks that the API reference matches `docs/api/openapi.yaml`. It does not run the simulator tests or the journey by itself, so start those yourself. A push to `main` that changes the server or the web app also publishes the server's image as `latest` and under its commit, once it has started on amd64 and arm64, and a tag such as `v1.2.3` publishes `1.2.3`.

## Layout

| Path | What it is | Owned by |
| --- | --- | --- |
| `App/` | The SwiftUI app | The iPhone parts, one screen or section each |
| `PendantKit/Sources/PendantKit` | Bluetooth, protocol, sync and storage | Background sync |
| `PendantKit/Sources/PendantSimulator` | The simulated pendant | Background sync |
| `PendantKit/Sources/SampleRecordings`, `App/Pendant/Samples`, `docs/app-review.md` | Trying the app without a pendant or a server | Sample recordings |
| `PendantKit/Sources/ServerKit` | The app's only client for the server | iPhone pairing |
| `PendantKit/Sources/ServerKit/Backup` | Uploading saved pages, and what the server confirmed | iPhone backup |
| `compose.yaml` | The API, the worker, the backup and Postgres | Server foundation, then Private access and backups, then End-to-end proof |
| `compose.build.yaml` | Builds the server from the checkout instead of using the published image | End-to-end proof |
| `compose.gpu.yaml` | NVIDIA override | Recordings, transcripts and search, then GPU proof |
| `compose.vulkan.yaml` | NVIDIA override for Cohere Transcribe | Better transcripts |
| `server/src/wordfob/*.py` | What every server part shares: start, migrations, queue, worker, errors | Server foundation |
| `server/src/wordfob/upgrade.py` | Trying an upgrade on a copy of the database first, and going back | Safe upgrades |
| `server/src/wordfob/backup_lock.py`, `commands/recovery_key.py` | Locking backup files, and the key that opens them | Locked backups |
| `server/src/wordfob/auth.py` | The token check | Server sign-in and upload |
| `server/src/wordfob/old_names.py`, `scripts/rename-to-wordfob` | What a server from before the name Wordfob still has, and renaming what is left | The name Wordfob |
| `server/src/wordfob/recordings/` | From pages to recordings, audio, transcripts | Recordings, transcripts and search |
| `server/src/wordfob/recordings/corrections.py`, `rewording.py`, `routes/corrections.py` | What the owner corrected, and putting it back into a new transcript | Corrections |
| `web/src/correcting.tsx`, `App/Pendant/Corrections/`, `PendantKit/Sources/ServerKit/Corrections/` | Correcting words and titles in both apps | Corrections |
| `server/src/wordfob/llm.py` | The one way to a language model, local or hosted | Summaries and recap |
| `server/src/wordfob/summaries/` | Titles, summaries, chapters, action items and recaps | Summaries and recap, then Chapters |
| `server/src/wordfob/asking/` | Finding what a question is about, and answers with links | Ask recordings |
| `server/src/wordfob/tools.py`, `tool_access.py` | What a tool can do at `/mcp`, and the check of its token | MCP server |
| `server/src/wordfob/routes/` | One module per group of routes | The part that adds the module |
| `server/src/wordfob/jobs/` | One module per kind of job | The part that adds the module |
| `server/src/wordfob/commands/` | One module per `wordfob` command | The part that adds the module |
| `server/src/wordfob/migrations/` | Numbered SQL | The part that adds the file |
| `docs/api/` | The API's one description, with examples | Whoever changes the API |
| `contracts/` | Cases that the tests of two languages both read | Recordings, transcripts and search |
| `scripts/journey`, `App/PendantUITests/JourneyUITests.swift` | The app and the server tested together | End-to-end proof |
| `scripts/simulator-line` | Whose turn it is to use the simulator on a Mac | Simulator line |
| `.github/workflows/image.yml` | Publishes the server's image | End-to-end proof |
| `.github/workflows/simulator.yml` | The app's simulator tests on a Mac at GitHub or Avrea | Simulator tests on Avrea |
| `DESIGN.md`, `design/` | The design reference and its tokens | Design reference |
| `docs/speakers.md`, `server/src/wordfob/people.py`, `recordings/line_names.py`, `routes/line_names.py` | Who speaks, and whose voice is whose | Speaker labels |
| `scripts/move-recordings` | Moving an iPhone's recordings from one app to another | Phone move |
| `server/src/wordfob/deletions.py`, `server/src/wordfob/erasing.py` | The list of deletions, and erasing what is on it | Deleting on the server |
| `docs/release.md`, `scripts/release` | Sending a version to TestFlight, and seeing it on the iPhone | TestFlight releases |
| `docs/private-access.md`, `docs/backups.md` | Reaching the server, and its backups | Private access and backups |
| `docs/encryption.md` | Encrypting the disks the server uses | Disk encryption |
| `docs/summaries.md` | Choosing a model for summaries and answers | Summaries and recap |
| `docs/setup.md`, `CONTRIBUTING.md`, `docs/api/README.md`, `scripts/api-reference` | Setting up, contributing and the API reference | Docs |
| `docs/scaling.md` | Running more workers, and keeping audio in a bucket | Workers and S3 |
| `docs/transcription.md`, `server/src/wordfob/vocabulary.py` | Choosing an engine, and the words it should know | Vocabulary and engines |
| `server/src/wordfob/recordings/cohere.py`, `loudness.py` | The default engine, and the loudness step ahead of every engine | Better transcripts |
| `server/src/wordfob/recordings/dots_scribe.py`, `dots_model.py`, `speech_cpp.py`, `word_times.py`, `server/scripts/speech-runner` | The engine that tells the speakers apart, its model and what runs it | Conversation model |
| `docs/accuracy.md`, `server/accuracy/`, `server/scripts/accuracy` | How accurate the engines are, and the check that keeps them so | Accuracy check |
| `docs/recaps.md`, `server/recaps/`, `server/scripts/recaps` | How good titles, summaries, action items and recaps are, on made-up recordings and a private copy of real days | Recap check |
| `server/src/wordfob/commands/read_aloud.py`, `recordings/read_aloud.py`, `word_errors.py` | The engines on one page the owner reads aloud, and how wrong words are counted | Own voice check |
| `server/src/wordfob/recordings/listed_names.py` | Names from the word list, after an engine that cannot read it | Names step |
| `docs/mcp.md` | Letting Claude and other tools in | MCP server |
| `docs/privacy.md`, `App/Pendant/Privacy/` | What is recorded, stored and sent, and where the app says so | Privacy in the app |
| `docs/app-store/`, `docs/support.md` | Wordfob's page in the App Store, the answers Apple asks for, and help for people who use the app | Store submission |
| `docs/export.md`, `server/src/wordfob/export.py` | Taking recordings out of the server, as a folder or a zip | Export |
| `App/Pendant/Deleting/`, `PendantKit/Sources/ServerKit/Deleting/`, `PageStore+Deletions.swift` | Deleting on the iPhone, and agreeing on it with the server | Deleting on the iPhone |
| `App/Pendant/Sharing/`, `PendantKit/Sources/ServerKit/Sharing/` | Sharing recordings from the iPhone | Export |
| `App/Pendant/Summaries/AddToReminders.swift`, `PendantKit/Sources/ServerKit/Sharing/MomentLink.swift` | Action items in Reminders, and the link back | Reminders |
| `App/Pendant/Extras/`, `App/PendantWidget/`, `PendantKit/Sources/ExtrasKit`, `PendantKit/Sources/WidgetSupport` | The lock, alerts, shortcuts and the widget | iPhone extras |
| `web/`, `server/tests/test_web_app.py` | The web app, and its browser tests | Web app |
| `web/src/server-page/`, `server/src/wordfob/changes.py`, `server/tests/test_admin*.py` | The page about the server itself, and who changed what | Admin page |
| `server/src/wordfob/routes/session.py`, `web.py` | A browser's sign-in, and serving the web app | Web app |

A folder in this table may not exist yet.

## Working side by side

Several parts are built at once, each in its own worktree.

- Add files. Do not edit a file another part owns. If a shared file has to change, keep it to the lines you need.
- Routes, jobs and commands are found by module name, so adding one edits no list. Each package's `__init__.py` says what a module needs.
- A new migration gets its number when its part starts, one that no open change holds, and keeps it whatever merges first. Never edit a merged migration: databases that have run it will not run it again. A migration keeps every page and its bytes, or the upgrade refuses it.
- Repeat a new or edited test ten times once, on the final code. After a rebase, run the server suite once. Repeat the ten rounds or the journey only when what came in changes something they test.
- A new table with an `owner_id` is named in `server/tests/test_erasing.py`, which says whether erasing a recording removes it, makes it again or keeps it. Queries for recordings join `SHOWN_RECORDING`, so what was deleted stays hidden.
- Tests start Docker under a random name and let Docker pick the port. No test uses a fixed host port or the plain project name, so several worktrees can run the gate at once.
- `docs/api/openapi.yaml` changes in the same pull request as the behavior it describes, and `scripts/api-reference` rebuilds `docs/api/reference.md` from it. The server's tests refuse a route it does not describe and an example that does not fit it.
- `docs/privacy.md` changes in the same pull request as anything that changes what is recorded, kept, sent or deleted. It is the privacy policy, and states facts that the code bears out. Settings opens it, so its address and its heading "Recording other people" stay.
- Python runs with uv. JavaScript uses pnpm.
- A route that changes how the server runs or who may use it takes `changes.Change` in place of `Database` and calls `changes.note` on it, so the web app's Server page can say who did it and when.
- What a browser may do is decided in `auth.py`: a route that takes `SignedIn` also refuses a request that another site made the browser send.

## Rules nobody may weaken

A page the pendant has freed is gone for good. The Safety section of `README.md` says when a page may be freed, and every rule there holds in every change:

- `PendantCommand.freeStorage` is the only command that removes anything. It can be built only from `VerifiedPages`, and only `PageStore` can make those.
- A page is freed only when its saved bytes have been flushed to the drive, read back through a second connection and matched to their hash.
- The copy arrived after the pendant had finished writing the page. One that is empty or cannot be read has to arrive the same way twice.
- Freeing starts at the pendant's oldest page and stops at the first page that fails. The page being written and the 8 before it are never freed.
- It happens only after the pendant has answered this app's own requests, and stops until a restart if the answers do not fit.
- Resetting the pendant, erasing its storage, changing its firmware and turning on encryption stay out of the code.

Only a part about freeing edits `PageStore.swift`, `PendantCommand.swift` or the freeing rounds in `PendantSession.swift`. A page leaves the phone only through `PageStore.eraseDue`, by the rules in the README's "Erasing what you deleted". The tests in `FreeingTests.swift` are not loosened to make a change pass. Nobody removes a rule from the Safety section.

Four more, for the server:

- What was said goes to a language model only through `llm.py`. With the local provider that connects to private addresses only, and the key is in the server's environment and nowhere else.
- `/mcp` is the one exception, and only for a tool the owner made a token for, which may have a model of its own. The server sends it nothing by itself, and its tools only read, in a transaction that Postgres keeps read-only.
- Nothing is published on any address but `127.0.0.1`, and Postgres is not published at all.
- Every table that holds someone's data has `owner_id NOT NULL`, and every query filters by it. A reference to another record carries the owner, as in migration `0001`, so Postgres refuses a mix-up.

One more, for the app: whatever shows or says something outside its own screens asks `extras.lock.isOn` first, and then says nothing about the pendant, the server or a recording. That goes for a notification, the widget, a shortcut's answer and anything iOS shows for the app, such as a title on the Lock Screen.

## Real recordings

Recordings are private. They are never fixtures, examples or attachments. Tests use the simulated pendant's speech, which is computer-generated, and the captured pages in `PendantKit/Tests/PendantKitTests/Fixtures`. The accuracy check downloads public speech instead, and none of it goes into git.

`server/scripts/recaps --live` is the one place where a change is tried on real recordings, and only on the owner's own computers with their yes. Its private folder is outside every checkout. No word, name or sound from it goes into git, a pull request or a hosted check, and the command uses no hosted model. A coding assistant reads that folder only if the owner allowed it. A made-up recording is never a real one reworded.

## Sample recordings

Someone without a pendant or a server, such as Apple's reviewer, sees the app's own screens over made-up recordings.

- A new feature shows there too. If it asks the server for something, `SampleServer` answers it. If it keeps something for the person's recordings, or puts it in the environment, `SampleScreens` hands it one that lives in the samples' folder. Forget that, and samples mix with real recordings.
- Samples are in a folder of their own, deleted on leaving and at the next start. They are never uploaded and nothing about them reaches the network.
- `docs/app-review.md` tells Apple how to open them, so it changes with what they show.

## Jobs

- `queue.enqueue` runs in the caller's transaction, so work is queued only if what it depends on is saved.
- No two workers have the same job. A worker renews its lock while it works; a job whose worker died goes to another once the lock ends, after a minute.
- A failed job waits 10 seconds, then twice as long each time, and is marked failed after 5 tries, or at once if its handler raises `queue.GivenUp`. A handler therefore has to be safe to repeat.
- Long work goes a part at a time: a run that saved one part returns `True`, and the job goes back in its place with its tries started over. Transcripts and speaker labels are made this way, 5 minutes of audio at a time (`recordings/parts.py`), so a restart loses at most one part, and new pages repeat only the end. An engine that sets `is_final` on what it heard has even the end kept, because hearing it again would take long.
- A worker takes only the kinds it has a handler for. Other kinds stay queued.
- A kind that sets `slow = True` waits until no other kind has a job due, so listing a new recording does not wait for hours of transcription. A higher number waits for the lower ones too: summaries are 2, recaps 3 and chapters for older summaries 5. `after` in `queue.enqueue` lets one job wait for another kind, as transcripts made again do for recaps.
- Whatever changes a transcript's words or times calls `queue_summary`, so its summary is written again. For a recording that may still grow it is `queue_summary_of_more`, which does that every 15 minutes at most.
- A recording has one transcript, made by one kind of job: the first time, when it has grown and when somebody asks for it again. Its words, title and summary stay until the new ones replace them. They go only when earlier pages arrive or change, because then the words are at wrong times. So a transcript with words can end before its recording does, and `content_sha256` says which pages it was made from.
- A new transcript replaces the lines of the old one, and `put_back` in `recordings/corrections.py` gives it the owner's corrections. Whatever saves new lines calls it in the same transaction.
- With a dedup key, one job waits and one runs at most. Work queued during a run is done after it.

## The app's name

- The app, the server and the project are **Wordfob**. Until the end of December 2026 the server and the project were OpenLimitless, and servers from then still run. `old_names.py`, `compose.yaml` and `server/scripts/setup` say what they need. Nothing new gets that name, and `scripts/rename-to-wordfob --check` finds it: rebase a branch from before onto `main`, then run the script without `--check`. The Xcode project, its targets and the package keep Pendant and PendantKit, "pendant" is the device, and Limitless is its maker.
- The bundle identifier is `com.upnorthmedia.wordfob`, and `.uitests` after it for the UI tests. It never changes: iOS takes another one for another app, with none of the recordings.
- The app group is `group.com.upnorthmedia.wordfob`. It holds one file, `widget.json`, which the app writes and the widget reads. The widget's identifier is the app's with `.widget` after it. `Signing.xcconfig` has the app's identifier, from which the other two are made.
- The pairing link starts with `wordfob://`, in the app, the server and the API description together.
- `wordfob://recording/...` opens a moment (`MomentLink.swift`). People keep these in their reminders, so its form never changes.
- The build number rises with every upload. `scripts/release build` takes it, and Apple refuses one that was used before. Raise `MARKETING_VERSION` for each release.
- `App/Pendant/PrivacyInfo.xcprivacy` declares the interfaces that Apple wants a reason for. The app and the package use one, UserDefaults. Add any other there in the change that starts using it.

## Local config

Neither file is in the repository, and neither is needed to run the tests.

- `Local.xcconfig`: one line, `DEVELOPMENT_TEAM = <your team ID>`. Needed only to install on an iPhone. A new worktree does not have it, so copy it from your own checkout.
- `.env`: the server's settings. `server/scripts/setup` writes it with a generated password. `docker compose up` also works without it.

Never commit either one, and never put a team ID, a password, a token, a private address or a path from your own computer in a commit.

## Commits and pull requests

- The subject is a plain sentence in the imperative, with a capital and no period, prefix or scope: `Free pendant storage once pages are verified on disk`.
- The body says why, wrapped at 72 columns. Leave it out when the subject is enough.
- Pull requests are squashed, so the title follows the same style.
- No em dashes, and no credit lines for tools.
- Close a note in `todo.md` by removing it in the change that settles it, and tick the item in `ROADMAP.md`.
