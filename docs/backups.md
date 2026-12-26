# Back up your server, and put a backup back

The server backs itself up. The first backup is made when it first starts, and then one a day. Each backup is restored into a second database right away and checked, so you know that it works before you need it.

A backup holds everything in the database: the pages from the pendant exactly as they came, the recordings and transcripts made from them, and the phones that are connected. Playable audio files are not in it, because the server makes them again from the pages.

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

An hour of recording takes about 12 MB in each backup. During a check, the disk with the database also needs room for a second copy of it.

A backup that failed its check never pushes out one that passed. Its name ends in `.unproven.dump`, and the server never restores it. The server deletes only files that it made itself.

## See how backups are doing

`curl http://127.0.0.1:8080/healthz` has the answer in `backups`:

- `none`: no backup has finished yet.
- `ok`: the newest backup was written and proven to restore.
- `failed`: the newest backup could not be written, or failed its check. `docker compose logs backup` says why, and names a damaged page.
- `late`: the newest backup is good, but the next one is long overdue. Look at `docker compose ps backup`.

`last_backup_at` and `last_restore_check_at` say when the last good backup finished and when one last passed its check.

To make a backup now, such as before an update:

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
- The worker makes any missing audio files again, which takes a while.

If the live database was itself damaged, so that its fresh backup fails the check, the command keeps the old database and says what it is called.

## Move to another computer

1. On the old computer, make a backup. Copy the newest file to a folder on the new one, and keep its name.

   ```sh
   docker compose exec backup openlimitless backup --now
   docker compose cp backup:/backups/<file> .
   ```

2. On the new computer, run `server/scripts/setup` in a terminal and give it that folder when it asks for one.
3. Start the server with `docker compose up --detach --wait`, then [put the backup back](#put-a-backup-back).
4. Give it a [private address](private-access.md). If it isn't the old one, connect each phone again.

A phone you revoked after that backup was made is let in again on the new computer. Revoke it there too, with `docker compose exec api openlimitless devices revoke <id>`.
