# Take your recordings out

You can copy your recordings out of OpenLimitless at any time, in formats other programs open. An export only reads. Nothing on your phone or your server changes, and nothing is marked as exported.

**An export is not encrypted.** Whoever can open the files can hear and read your recordings.

## From the iPhone

- **One recording:** open it, then press the share button at the top.
- **Several:** press Select above the newest day, pick them, then press Share.

The iPhone's own share sheet opens. From there you can save the files, send them with AirDrop or hand them to another app.

- The audio is an M4A file, which nearly any device plays.
- The transcript is a text file that says when each line was said, in the time zone your iPhone is in, and by whom once the server has worked out the [speakers](speakers.md). A speaker you have not named is "Speaker 1", "Speaker 2" and so on. You get one if your server has made it, or if the iPhone has kept a copy from when you last read it. Without a server you get the audio alone.
- A part that is encrypted is left out, and the app says so. Only Limitless had the key.

The app makes these files when you press Share and removes them when you are done with the share sheet. If the app was stopped before that, it removes them the next time it starts.

## From your server

In the folder with `compose.yaml`, make a folder that only you can open and export into it:

```sh
mkdir -m 700 "My recordings"
docker compose run --rm --volume "$PWD/My recordings:/export" --user "$(id -u):$(id -g)" api openlimitless export /export
```

`--user` makes the files yours. For only some days, add the first and the last, or one of them:

```sh
docker compose run --rm --volume "$PWD/My recordings:/export" --user "$(id -u):$(id -g)" api openlimitless export /export --from 2026-12-01 --to 2026-12-24
```

A recording belongs to the day it started, in the time zone `OPENLIMITLESS_TIME_ZONE` in `.env`, or UTC without one. A recording from before the pendant knew the date belongs to no day, so it comes only with an export of everything.

An hour of audio takes about 12 MB.

## What is in it

```
My recordings/
  2026-12-24/
    2026-12-24_15-04-05.opus
    2026-12-24_15-04-05.txt
    2026-12-24_15-04-05.json
  unknown-date/
    recording-100.opus
    ...
  SHA256SUMS
```

| File | What it holds |
| --- | --- |
| `.opus` | The audio exactly as the pendant recorded it: Opus, in an Ogg file. VLC, Firefox and ffmpeg open it. |
| `.txt` | The transcript to read, with the [speaker](speakers.md) and when they spoke, such as `6:15 PM`. The header names the server's time zone. When the time is unknown, the line shows the elapsed playback time. What you [corrected](transcription.md#correct-what-was-heard) is in your words. The title, the summary and what there is to do come first, if you had them [written](summaries.md). It is there once the server has made the transcript. |
| `.json` | The same for programs, with a time for each word, what was heard in each line and title you corrected, and corrections that no longer fit. It is what [`GET /v1/recordings/{id}/transcript`](api/reference.md#get-v1recordingsidtranscript) answers. |
| `SHA256SUMS` | A fingerprint of each file. |

If two recordings started in the same second, the second one's name ends in `-2`.

The command says which recordings are encrypted, how many have no transcript yet, and which audio it had to leave out. If audio is missing that should be there, it ends with an error.

## Check a copy

After you have copied the folder somewhere else, this says whether every file arrived whole:

```sh
cd "My recordings"
shasum --algorithm 256 --check SHA256SUMS
```

On Linux, `sha256sum --check SHA256SUMS` does the same.

`SHA256SUMS` is written last. An export that was interrupted leaves `SHA256SUMS.unfinished` in its place, and no file that looks whole and isn't. Run the same command again to finish it.

## Export again into the same folder

Only files that are new or have changed are written, such as a transcript that was made since. Files from earlier exports stay and stay in the list, also when the recording is no longer on your server.

New pages from the pendant can join two recordings or make one start earlier. The export then writes the recording under its new name, and the files under the old name stay beside it.

An export refuses a folder whose `SHA256SUMS` it did not write.

## As a zip, for programs

`GET /v1/export` sends the same files as a zip, with a `MISSING.txt` if something had to be left out. It takes a [token](api/README.md):

```sh
curl -fo recordings.zip "http://127.0.0.1:8080/v1/export?from=2026-12-01&to=2026-12-24" -H "Authorization: Bearer $TOKEN"
```

Ask for one recording with `?recording=<id>`, or leave both out for everything. The [reference](api/reference.md#get-v1export) has the details. The zip is made while it is sent, so a download cannot be resumed. One that broke off does not open.
