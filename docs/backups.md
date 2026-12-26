# Back up your server, and put a backup back

The server backs itself up. The first backup is made when it first starts, and then one a day. Each backup is restored into a second database right away and checked, so you know that it works before you need it.

A backup holds everything in the database: the pages from the pendant exactly as they came, the recordings and transcripts made from them, and the phones and [tools](mcp.md) that may connect. Playable audio files are not in it, because the server makes them again from the pages.

**A backup is not encrypted.** Whoever can read the file can read your recordings. On the server only the user that runs the backups can. [Encrypt the disk you put them on](encryption.md), and look after it.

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
| `OPENLIMITLESS_BACKUP_EVERY_HOURS` | How often the server backs itself up | 24 |
| `OPENLIMITLESS_BACKUP_KEEP` | How many backups to keep | 7 |
| `OPENLIMITLESS_BACKUP_FOLDER` | The folder they go in | Docker's own storage |
| `OPENLIMITLESS_BACKUP_USER` | Who owns that folder, as `user:group` in numbers | The server's own user |

An hour of recording takes about 12 MB in each backup. During a check, the disk with the database also needs room for a second copy of it. Without that room the check fails, and nothing is written there.

A backup that failed its check never pushes out one that passed. Its name ends in `.unproven.dump`, and the server never restores it. The server deletes only files that it made itself.

## See how backups are doing

`curl http://127.0.0.1:8080/healthz` has the answer in `backups`:

- `none`: no backup has finished yet.
- `ok`: the newest backup was written and proven to restore.
- `failed`: the newest backup could not be written, or failed its check. `docker compose logs backup` says why, and names a damaged page.
- `late`: the newest backup is good, but the next one is long overdue. Look at `docker compose ps backup`.

`last_backup_at` and `last_restore_check_at` say when the last good backup finished and when one last passed its check.

To make a backup now:

```sh
docker compose exec backup openlimitless backup --now
```

## Put a backup back

This replaces everything in the live database with what is in the backup.

1. List the backups, newest first, and choose one marked `restore checked`. The time in each name is UTC.

   ```sh
   docker compose exec backup openlimitless restore
   ```

2. Stop the parts that use the database.

   ```sh
   docker compose stop api worker
   ```

3. Restore the one you chose.

   ```sh
   docker compose exec backup openlimitless restore <file> --replace-live-database
   ```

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

If the live database was itself damaged, so that its fresh backup fails the check, the command keeps the old database and says what it is called.

## What an update does first

When a new version has to change the database, the backup service gets it ready before anything else uses it:

1. It makes a backup, restores it into a second database and checks it, as it does every day.
2. It makes the change in that second database, and checks every page in it again.
3. Only then does it change the live database.

That takes a little longer than a daily backup and needs the same room. Until it is done, `/healthz` says `upgrading`, and phones keep what they could not send and try again. `docker compose logs --follow backup` shows how far it is.

If a step fails or the computer stops half way, the live database is as it was. `/healthz` says `not_upgraded`, and `docker compose logs backup` says why, such as a full disk. It tries again every hour. To try at once, run `docker compose restart backup`. The version before still runs too: put its name in `.env`, as below.

Once a newer version has changed the database, an older one does not start with it. Its log names the version to use. The first versions, which did not note their name, lack that check and start anyway, so go back as below before you start one of them.

### Go back to the version before

This undoes the last change an update made to the database, and keeps every page that came since. It needs the backup made just before that change, which is kept as long as any other: a week, unless you changed the settings above.

1. See what it would do. This changes nothing. If other versions ran the database as it is now, it lists them first: to run one of those, put its line in `.env` and go on with step 4.

   ```sh
   docker compose exec backup openlimitless go-back
   ```

2. Stop everything that uses the database, and go back.

   ```sh
   docker compose stop api worker backup
   docker compose run --rm backup openlimitless go-back --replace-live-database
   ```

3. Put the line it prints in `.env`. It looks like `OPENLIMITLESS_IMAGE=ghcr.io/upnorthmedia/openlimitless:<commit>`.
4. Start that version.

   ```sh
   docker compose up --detach --wait
   ```

It stays on that version until you remove the line and update again. If that version does not fit the newer `compose.yaml`, `git checkout <commit>` gets the files that belong to it.

The command backs up the live database first, and that backup counts among those to keep. Pages are the recordings exactly as they came, so the older version makes the audio and transcripts of the newer ones again. Everything else is as it was before the update: connect a phone again if you connected it since, and repeat what you changed since, such as a name. A tool's token made since has to be made again too. A phone or a token you revoked stays revoked. A page that was damaged on the server is left out and named, and a phone that still has it sends it again.

The first versions did not note their name, and neither does one you build yourself. The command says so. Docker keeps the image of such a version until you remove it. Find it by its date, give it a name, and put `OPENLIMITLESS_IMAGE=openlimitless:before` in `.env`:

```sh
docker image ls --filter dangling=true --format '{{.ID}}  {{.CreatedAt}}'
docker tag <id> openlimitless:before
```

## Move to another computer

1. On the old computer, make a backup. Copy the newest file to a folder on the new one, and keep its name.

   ```sh
   docker compose exec backup openlimitless backup --now
   docker compose cp backup:/backups/<file> .
   ```

2. On the new computer, run `server/scripts/setup` in a terminal and give it that folder when it asks for one.
3. Start the server with `docker compose up --detach --wait`, then [put the backup back](#put-a-backup-back).
4. Give it a [private address](private-access.md). If it isn't the old one, connect each phone again.

A phone you revoked after that backup was made is let in again on the new computer. Revoke it there too, with `docker compose exec api openlimitless devices revoke <id>`. The same goes for a tool's token, with `docker compose exec api openlimitless tokens revoke <id>`.
