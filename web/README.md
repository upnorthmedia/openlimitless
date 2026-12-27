# Web app

Recordings by day, playback with the transcript, summaries, search, answers to questions, and a page about the server itself, in any current browser. The server serves it at its own https address, so `docker compose up` is all it takes. `docs/setup.md` says how to sign in.

## Work on it

It needs Node 24 or newer and [pnpm](https://pnpm.io).

```sh
pnpm install
pnpm dev
```

`pnpm dev` passes what the page asks for on to the server at `127.0.0.1:8080`, or the port in `OPENLIMITLESS_PORT`. Sign in with a code from `docker compose exec api openlimitless pair`. Use Chrome or Firefox: Safari keeps the sign-in only over https.

Before a pull request:

```sh
web/scripts/test
```

It checks format, lint, types and the unit tests, builds the app, and then uses it in Chromium, Firefox and WebKit against a real server. It also needs [uv](https://docs.astral.sh/uv/) and Docker, and downloads the three browsers the first time, about 500 MB. Firefox needs a sound output to play, so a Linux server without one needs PulseAudio running. On macOS the browser run uses a fresh application-data home so Firefox starts without using your installed profile. The gate removes that home when it exits. Arguments go to pytest, such as `web/scripts/test -k "search and firefox"`. `pnpm format` fixes the format.

The browser tests are in `server/tests/test_web_app.py`, and those for the Server page in `test_admin_page.py`, beside the server's own, because they share its database and its simulated pendant.

GitHub runs one job per browser. To run one the same way, use `web/scripts/test --parallel firefox` (or `chromium` or `webkit`). It takes that browser's cases from the same pytest collection and runs three groups at once, each with its own Postgres and server. Firefox runs the Server page tests on their own first to avoid competing for focus. The Chromium job also checks the image's web build.

## How it's built

- **[Preact](https://preactjs.com), TypeScript and [Vite](https://vite.dev).** The page holds the key to someone's private recordings, so everything that runs in it should be small enough to know. Preact is one package with no others behind it, about 5 KB on the wire, and its components are plain TypeScript that `tsc` checks. The whole app is about 30 KB.
- **No router and no state library.** There are four pages: the list, a recording, an answer and the server. `src/place.ts` reads and writes the address, and `src/store.ts` is the only way a component hears about a change.
- **Static files.** The build puts `index.html` and `assets/` in `dist/`. `server/src/openlimitless/routes/web.py` serves them, with a security policy that lets the page load and send nothing beyond its own server.
- **Looks** come from `DESIGN.md` and `design/tokens.css`. Colors, sizes and the font are not written a second time here.

## Sound

The server keeps a recording as Ogg Opus. Chrome and Firefox play that as it is. Safari plays it too, but guesses its length: measured on Safari 27 with an hour of speech, pressing a word 20 minutes in played one that was a minute away.

So the page asks for `format=mp4`. The same Opus packets come with an MP4 header in front that says where each one is. Nothing is encoded again and no second file is kept.

An hour of test tones, each saying its own time, showed where every browser lands. In Chrome and Firefox the sound was within a twentieth of a second of the player's time. In Safari it was too at the first jump, and after that it was read a second late, by the same amount 17 seconds in and an hour in. Safari's engine did the same with WAV and AAC copies of those tones, so that second belongs to the way the page was listened to, Web Audio, and not to this format. The tests don't repeat this. They check the times a browser reports.
