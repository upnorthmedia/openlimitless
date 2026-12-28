# Back up your server, and put a backup back

The server backs itself up. The first backup is made when it first starts, and then one a day. Each backup is restored into a second database right away and checked, so you know that it works before you need it.

A backup holds everything in the database: the pages from the pendant exactly as they came, the recordings and transcripts made from them, and the phones and [tools](mcp.md) that may connect. Playable audio files are not in it, because the server makes them again from the pages.

**Without a recovery key, whoever can read a backup can read your recordings.** With one, the file is of no use to anyone who does not have the key too. `server/scripts/setup` makes it.

## Lock backups with a recovery key

Run `server/scripts/setup` in a terminal. After its other questions it makes a key, shows it once and asks for the last part of it back. Only when that is right does the server start to lock its backups, from the next one on. It encrypts each one before it reaches the backups folder. Backups made before stay as they are, still restore, and go when newer ones take their place.

**Keep the key somewhere other than the server:** in a password manager on your phone, or on paper. The server has a copy, because it opens every backup to check it. The copy is in Docker's storage beside the database password, and never in the backups folder, in a log or in an answer from the server. Whoever controls the server can read it, as they can read the recordings themselves.

To see the key again:

```sh
docker compose run --rm recovery-key
```

### What a lost key costs

- **You lose your copy.** Nothing is lost as long as the server runs: the command above shows the key again.
- **The server loses its copy**, or the copy is damaged. The server goes on recording and transcribing, but makes no more backups, and `/healthz` says `failed`. It does not go back to backups that anyone can read. Give it the newest key you kept, then make a backup:

  ```sh
  docker compose run --rm recovery-key enter
  docker compose exec backup wordfob backup --now
  ```

  Older backups may need an older key. Enter that one after the newest: the server then opens them without asking, and still locks new ones with the newest.

- **Both are gone.** Nobody can open the backups that were locked with that key, and this project has no copy of it. If the server's database is still there, make a new key with `docker compose run --rm recovery-key make`, and the next backup holds everything again. If you only have an older key, do the same: it still opens the backups that were locked with it, but the server no longer takes it for new ones. If the database is gone too, what is left is what your iPhone holds and any backup that was not locked.

### Check your copy before you erase a server

The server's copy goes when you erase its disk, install its system again, or give the computer away. `.env` does not have the key. Without it, a locked backup is of no use, so check first that you have the right one:

1. See which key your backup needs. `locked` means the one the server uses now, and `locked with an older key` means one from before.

   ```sh
   docker compose exec backup wordfob restore
   ```

2. Show the keys, the newest first, and compare all 74 characters with your copy. Keep every key that a backup you want still needs.

   ```sh
   docker compose run --rm recovery-key
   ```

### Change the key

Do this if someone may have seen it:

```sh
docker compose run --rm recovery-key change
```

It shows the new key and asks for part of it, as the first time. The next backup is locked with the new key. The server keeps the older one too, so older backups still restore and are deleted in their turn. Keep your copy of the older key until they are gone, which takes a week unless you changed the settings below. Whoever has both an older backup and the older key can still open it.

### What a locked backup is

It is an [age](https://age-encryption.org) file, its name ends in `.age`, and the recovery key is an age key. We chose age because its format is published and several independent programs read it, so your backups do not depend on this server. It also checks the file as it opens it, and refuses one that was changed or cut off. The server writes it with [pyrage](https://github.com/woodruffw/pyrage), which is [rage](https://github.com/str4d/rage), the format's Rust version, for Python.

To open one without the server, install `age` and the Postgres programs. The key and what comes out are both readable, so put them in a new folder that only you can open, away from the backups:

```sh
private=$(mktemp -d)
cat > "$private/key.txt"
```

Paste the key, press Enter and then Ctrl-D. Then open the backup:

```sh
age --decrypt --identity "$private/key.txt" --output "$private/backup.dump" <file>
pg_restore --list "$private/backup.dump"
```

When you are done, delete both. A deleted file can often be found again, so do all of this on an [encrypted disk](encryption.md).

```sh
rm -r "$private"
```

## Put backups on another disk

Until you choose a folder, backups go in Docker's own storage, on the same disk as the database. That helps against a mistake, but not against a broken disk.

Run `server/scripts/setup` in a terminal and give it a folder when it asks, then:

```sh
docker compose up --detach --wait
```

The server makes a backup there at once. Backups made before stay where they were.

If the disk is missing, no backup is written anywhere else. `/healthz` says `failed`, or turns `late` where Docker does not start the backup service without the folder, as on a Mac. Connect the disk, then run:

```sh
docker compose restart backup
```

On a Mac, quit Docker Desktop before you eject the disk. Until then it keeps the folder open.

## Settings

These are in `.env`. Run `docker compose up --detach --wait` after a change.

| Setting | What it does | Without it |
| --- | --- | --- |
| `WORDFOB_BACKUP_EVERY_HOURS` | How often the server backs itself up | 24 |
| `WORDFOB_BACKUP_KEEP` | How many backups to keep | 7 |
| `WORDFOB_BACKUP_FOLDER` | The folder they go in | Docker's own storage |
| `WORDFOB_BACKUP_USER` | Who owns that folder, as `user:group` in numbers | The server's own user |

An hour of recording takes about 12 MB in each backup. During a check, the disk with the database also needs room for a second copy of it. Without that room the check fails, and nothing is written there.

A backup that failed its check never pushes out one that passed. Its name has `.unproven` in it, and the server never restores it. The server deletes only files that it made itself.

## See how backups are doing

The **Server** page of the [web app](setup.md#use-it-in-a-browser) says when the last backup was made, when one last passed its check, and what went wrong if the last one failed.

`curl http://127.0.0.1:8080/healthz` has the answer in `backups`:

- `none`: no backup has finished yet.
- `ok`: the newest backup was written and proven to restore.
- `failed`: the newest backup could not be written, or failed its check. `docker compose logs backup` says why, and names a damaged page. If the server has lost its recovery key, [give it back](#what-a-lost-key-costs).
- `late`: the next backup is long overdue, or the clock moved back and a new backup is due. Look at `docker compose ps backup`.

If the clock was set back and the last backup is now dated in the future, the server tries a backup right away, then resumes its usual schedule. The server keeps new backups in creation order, not date order. For backups made by older versions, it only knows their recorded dates.

`last_backup_at` and `last_restore_check_at` say when the last good backup finished and when one last passed its check.

To make a backup now, press **Back up now** on that page, or run:

```sh
docker compose exec backup wordfob backup --now
```

## Put a backup back

This replaces everything in the live database with what is in the backup, except for what must not go back in time: the history of the backups, what you revoked, and the list of who changed what on the Server page. It also ends every pairing code. It is a command on purpose: the web app does not offer it.

1. List the backups and choose one marked `restore checked`. The list sorts by the UTC dates in the file names, which may differ from the order the backups were made in if the clock was set back.

   ```sh
   docker compose exec backup wordfob restore
   ```

2. Stop the parts that use the database.

   ```sh
   docker compose stop api worker
   ```

3. Restore the one you chose.

   ```sh
   docker compose exec backup wordfob restore <file> --replace-live-database
   ```

   If it is locked with a recovery key that this server does not have, the command asks for that key. A wrong one is refused, and nothing changes.

   A server that never had a key locks the backup it makes first with the one you type. Give it that key afterwards with `docker compose run --rm recovery-key enter`: it makes no more backups before that. A server that lost its key needs [its newest one, or a new one](#what-a-lost-key-costs), before it restores. Someone may have seen an older key, so that one must not open what was recorded since.

4. Start them again.

   ```sh
   docker compose up --detach --wait
   ```

The command backs up the live database first, then loads your backup beside it and checks it. Only when all of that has worked do the two change places. If anything fails before that, the live database stays as it was. To undo a restore, restore the backup it made first.

Afterwards:

- Phones check all their pages again, and send the ones the server no longer has.
- A phone that was connected after the backup was made has to be connected again. A phone you revoked stays revoked.
- A tool's token made after the backup has to be made again. A token you revoked stays revoked.
- The worker makes any missing audio files again, which takes a while.
- [What you deleted](#recordings-you-deleted) since the backup was made does not come back.

Keep `revoked-tokens.json` with the backups if the server has made it. It records the IDs and revocation times of phones and tools, even if their rows are gone. It holds no credentials or recordings. Use a version that keeps this record when restoring a backup after going back; older restore commands do not read it.

If the live database was itself damaged, so that its fresh backup fails the check, the command keeps the old database and says what it is called. That one can still hold recordings you deleted, so drop it once you don't need it.

## Recordings you deleted

A deleted recording is hidden at once: from lists, search, transcripts, summaries and playback. You have 30 days to undo that. Then the server erases it, or sooner if you ask it to: its pages in every copy, its audio, its transcript with what you corrected, and all that was made from them. A recap that used it is written again without it. If you deleted it on an iPhone while the server was away, the 30 days still begin on that day: when they are over, the iPhone tells the server to erase it.

**Backups made before then still hold it, until newer ones replace them.** With the settings above, that is 7 days after it was erased, so 37 days after you deleted it. If backups stop working, the old ones stay longer. `GET /v1/deletions` gives the date for each deletion, and says how backups are doing.

Putting a backup back does not bring back what you deleted since. The server keeps a list of deletions, and applies it to the backup before anything can connect to it. The same goes for a person you removed, and their voice. [A new computer](#move-to-another-computer) has only the list in the backup itself, until an iPhone that deleted more connects and sends its own list again. Going back to the version before an update [keeps to the list too](#go-back-to-the-version-before).

The server knows nothing of copies made outside it, such as [an export](export.md), backups in a folder you used before, one you copied or a snapshot of the disk. Delete those yourself.

## What an update does first

When a new version has to change the database, the backup service gets it ready before anything else uses it:

1. It makes a backup, restores it into a second database and checks it, as it does every day.
2. It makes the change in that second database, and checks every page in it again.
3. Only then does it change the live database.

That takes a little longer than a daily backup and needs the same room. Until it is done, `/healthz` says `upgrading`, and phones keep what they could not send and try again. If a command such as `wordfob tokens` or `wordfob vocabulary` says the server is being upgraded, try again after the update. `docker compose logs --follow backup` shows how far it is.

If a step fails or the computer stops half way, the live database is as it was. `/healthz` says `not_upgraded`, and `docker compose logs backup` says why, such as a full disk or a lost recovery key. It tries again every hour. To try at once, run `docker compose restart backup`. The version before still runs too: put its name in `.env`, as below.

Once a newer version has changed the database, an older one does not start with it. Its log names the version to use. The first versions, which did not note their name, lack that check and start anyway, so go back as below before you start one of them.

### Go back to the version before

This undoes the last change an update made to the database, and keeps every page that came since. What you corrected or named since then is lost. It needs the backup made just before that change, which is kept as long as any other: a week, unless you changed the settings above.

1. See what it would do. This changes nothing. If other versions ran the database as it is now, it lists them first: to run one of those, put its line in `.env` and go on with step 4.

   ```sh
   docker compose exec backup wordfob go-back
   ```

2. Stop everything that uses the database, and go back.

   ```sh
   docker compose stop api worker backup
   docker compose run --rm backup wordfob go-back --replace-live-database
   ```

3. Put the line it prints in `.env`. It looks like `WORDFOB_IMAGE=ghcr.io/upnorthmedia/wordfob:<commit>`.
4. Start that version.

   ```sh
   docker compose up --detach --wait
   ```

It stays on that version until you remove the line, and one with `OPENLIMITLESS_IMAGE` if there is one, and update again. If that version does not fit the newer `compose.yaml`, `git checkout <commit>` gets the files that belong to it.

**A version from when this project was called OpenLimitless** knows only its old names, and the command says when it is one. Its image is `ghcr.io/upnorthmedia/openlimitless`, and it runs with the newer `compose.yaml`.

- It reads only settings that start with `OPENLIMITLESS_`. Look into `.env` before step 4. For each line that starts with `WORDFOB_`, except `WORDFOB_IMAGE`, delete the line with the old name if there is one, and write `OPENLIMITLESS_` in place of `WORDFOB_`. The new one is what counted until now.
- Where it tells you to set `OPENLIMITLESS_IMAGE`, set `WORDFOB_IMAGE`: the newer `compose.yaml` reads that one first.
- Its command is `openlimitless`, as in `docker compose exec api openlimitless pair`.
- It restores only backups whose names start with `openlimitless-`. To restore a newer one there, make a copy with such a name, and delete the copy afterwards:

  ```sh
  docker compose exec backup sh -c 'cp /backups/wordfob-<rest> /backups/openlimitless-<rest>'
  ```

The command backs up the live database first, and that backup counts among those to keep. Pages are the recordings exactly as they came, so the older version makes the audio and transcripts of the newer ones again. Everything else is as it was before the update: connect a phone again if you connected it since, and repeat what you changed since, such as a name. A tool's token made since has to be made again too. A phone or a token you revoked stays revoked. A page that was damaged on the server is left out and named, and a phone that still has it sends it again.

What you deleted stays deleted, and a person you removed stays removed. But a version from before deleting was possible has no list of what you deleted. It would show those recordings again, or take them back from a phone. So while anything is on that list, the command refuses to go back to such a version. It says so in step 1, with how many recordings there are, and changes nothing. Undo each of those deletions first, or stay on the version you have. Once the 30 days of one are over it cannot be undone, and then there is no way back to such a version.

A version from before there were recovery keys makes backups that are not locked, and leaves the locked ones alone.

The first versions did not note their name, and neither does one you build yourself. The command says so. Docker keeps the image of such a version until you remove it. Find it by its date, give it a name, and put `WORDFOB_IMAGE=wordfob:before` in `.env`:

```sh
docker image ls --filter dangling=true --format '{{.ID}}  {{.CreatedAt}}'
docker tag <id> wordfob:before
```

## Move to another computer

1. On the old computer, make a backup. Copy the newest file to a folder on the new one, and keep its name.

   ```sh
   docker compose exec backup wordfob backup --now
   docker compose cp backup:/backups/<file> .
   ```

   If its name ends in `.age`, only its recovery key opens it: [check your copy](#check-your-copy-before-you-erase-a-server) now. Keep the old server until the backup is back on the new one, if you can.

2. On the new computer, run `server/scripts/setup` in a terminal and give it that folder when it asks for one. To go on with the recovery key you have, type `no` when it offers to make one, then run `docker compose run --rm recovery-key enter`.
3. Start the server with `docker compose up --detach --wait`, then [put the backup back](#put-a-backup-back). If you made a new key, it asks for the old computer's.
4. Give it a [private address](private-access.md). If it isn't the old one, connect each phone again.

If the old backups folder has a `revoked-tokens.json` file, copy it with the backup before restoring. If the backup predates a revocation that the new server has no record of, revoke that phone or tool again using `docker compose exec api wordfob devices revoke <id>` or `docker compose exec api wordfob tokens revoke <id>`. A recording you deleted after that backup was made is there again on the new computer, and so is a person you removed, so do the same there.
