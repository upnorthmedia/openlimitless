# Encrypt the disks that hold your recordings

Encrypt two disks: the one your server runs on, and the one its backups go to. Whoever takes an encrypted disk, or the computer while it is off, can't read what is on it without your password.

`server/scripts/setup` says whether both are encrypted. Run it again at any time: it keeps your settings.

Steps that change a disk are marked with how far they were tried. The other commands here change nothing, and each was run on macOS 27 or Debian 13.

## What it covers

| | Whole-disk encryption |
| --- | --- |
| Audio, transcripts, search and playable audio files | Covered |
| Backups in Docker's own storage | Covered, on the same disk |
| Backups in a folder on another disk | Only if you encrypt that disk too, or [lock the backups with a recovery key](backups.md#lock-backups-with-a-recovery-key) |
| A backup you copy somewhere else | Not covered: only its recovery key locks it |
| Playable audio files you keep in a bucket (`docs/scaling.md`) | Not covered: each is only as private as the bucket |
| Someone signed in to the running server, or a program running there | Not covered: the disk is open while the server runs |
| Copies you export, or a Time Machine disk | Not covered: each is as private as the place you keep it |

### Why the audio in the database has no lock of its own

Encrypting only the audio pages in the database would leave every transcript, the search index and the playable audio files readable. The server needs the key to transcribe, so the key would sit on the same computer. Losing it would cost the audio in every backup too. Encrypting the whole disk covers all of it, with a password that isn't on the disk.

## Check it yourself

On a Mac, `fdesetup status` says whether FileVault is on. For every other disk, look for its name in this list. `FileVault: Yes` means it is encrypted, and `Encryption Progress` that macOS is still working on it:

```sh
diskutil apfs list
```

A disk that isn't in the list isn't APFS. One formatted as ExFAT isn't encrypted by macOS.

On Linux, `lsblk` draws each disk with what is on it. The folder is on an encrypted disk if there is a line of type `crypt` between the disk and the place where it is mounted. Swap should have one too, because it can hold parts of a transcript.

```sh
lsblk
docker info --format '{{.DockerRootDir}}'
```

The second command says where Docker keeps the server's data, usually `/var/lib/docker`.

Setup can't tell when Docker isn't running, or for a network drive, a disk image, ZFS, or a Mac that runs Docker without Docker Desktop. On Linux it sees only LUKS. It says "not encrypted" for a rented server whose provider encrypts the disks, where the provider holds the key, and for a disk that encrypts itself.

## Turn it on

### A Mac

*Not run for this guide. These are [Apple's steps](https://support.apple.com/guide/mac-help/protect-data-on-your-mac-with-filevault-mh11785/mac).*

1. Open System Settings > Privacy & Security > FileVault and turn it on.
2. Write down the recovery key and keep it away from the Mac.

A Mac with Apple silicon or a T2 chip always encrypts its disk, but until FileVault is on, the disk opens without your password.

### A Linux server

*Not run for this guide.*

The disk Linux starts from is best encrypted while installing it. Choose "Guided - use entire disk and set up encrypted LVM" in [Debian's installer](https://www.debian.org/releases/stable/amd64/ch06s03.en.html), or the option to encrypt the LVM group with LUKS in Ubuntu Server's. Both encrypt swap too.

For a server that is already running, installing again erases its disk, and the server's copy of the recovery key for backups with it. Before you do that:

1. Put a backup and your `.env` on another disk.
2. If the backup's name ends in `.age`, [check that you have its recovery key](backups.md#check-your-copy-before-you-erase-a-server) somewhere else. It is not in `.env`, and without it you cannot get your recordings back from that backup.

Once Linux is back, follow [Move to another computer](backups.md#move-to-another-computer). If your `.env` is from when this project was called OpenLimitless, first remove `OPENLIMITLESS_IMAGE` if it is there, and [give the other settings their new names](setup.md#if-your-server-was-called-openlimitless). With the old ones, the server takes the new computer for one that lost its storage, and does not start.

### A backup disk on a Mac

*The steps in Finder were not run for this guide. They are [Apple's](https://support.apple.com/guide/mac-help/encrypt-disks-memory-cards-protect-information-mh40593/mac).*

1. Connect the disk, Control-click it in the Finder's sidebar and choose Encrypt.
2. Choose a password that isn't the Mac's, and keep it with your recovery key. There is no recovery key for this disk.
3. Leave the disk connected until `diskutil apfs list` no longer shows `Encryption Progress` for it.

What is on the disk stays there. If Finder doesn't offer Encrypt, the disk has to be erased as "APFS (Encrypted)" in [Disk Utility](https://support.apple.com/guide/disk-utility/encrypt-protect-a-storage-device-password-dskutl35612/mac).

### A backup disk on Linux

**This erases the disk.** *Run on an empty virtual disk, on Debian 13.*

1. Install `cryptsetup`, connect the disk and find its name. The steps below call it `/dev/sdX`.

   ```sh
   lsblk -o NAME,SIZE,TYPE,MODEL,MOUNTPOINTS
   ```

2. Encrypt it, open it and put a file system on it.

   ```sh
   sudo cryptsetup luksFormat /dev/sdX
   sudo cryptsetup open /dev/sdX backups
   sudo mkfs.ext4 /dev/mapper/backups
   sudo mkdir -p /mnt/backups
   sudo mount /dev/mapper/backups /mnt/backups
   ```

3. Make a folder on it that you own, and give setup `/mnt/backups/wordfob` when it asks.

   ```sh
   sudo mkdir /mnt/backups/wordfob
   sudo chown "$(id -u):$(id -g)" /mnt/backups/wordfob
   ```

4. Add a second password as your recovery key, and copy the disk's header. The disk can't be opened if its header is damaged, even with the password.

   ```sh
   sudo cryptsetup luksAddKey /dev/sdX
   sudo cryptsetup luksHeaderBackup /dev/sdX --header-backup-file header.img
   ```

   Keep `header.img` on another disk. With it and a password that worked when you made it, the disk opens.

If setup already wrote a folder to `.env`, it won't ask again. Change `WORDFOB_BACKUP_FOLDER` there and run `docker compose up --detach --wait`.

## Passwords and recovery keys

These open your disks. The recovery key that opens [locked backups](backups.md#lock-backups-with-a-recovery-key) is another one, made by the server, and you need to keep it too.

You hold them, and nobody else does. This project has no copy and can't open your disk. On a Mac, you can also let your iCloud account unlock it, and then your Apple Account is a way in.

- **You lose the password:** the recovery key opens the disk.
- **You lose both:** everything on that disk is gone for good. If it's the server's, you still have the recordings that are on your iPhone and the backups on any other disk you can open. A locked backup also needs its own recovery key, so [keep that one](backups.md#what-a-lost-key-costs) away from the server too. Transcripts can be made again from the audio.
- **You keep them only on the server:** then you have lost both when you need them. Keep them in a password manager on your phone, or on paper somewhere else.

## After a restart

An encrypted server doesn't come back by itself after a restart or a power cut: someone has to enter the password first. Until then nothing is transcribed or backed up. The pendant and your iPhone go on working, and the phone sends what it saved once the server is back.

**A Mac.** Enter your password at the login screen. Docker Desktop starts when you sign in, if you turn on "Start Docker Desktop when you sign in to your computer" in its settings, and it starts the server.

From a distance, a Mac with Apple silicon and macOS 26 or later can be [unlocked over SSH](https://support.apple.com/guide/security/sec8447f5049/web). *This was not tried for this guide.* Prepare it while you're at the Mac: turn on Remote Login and Screen Sharing in System Settings > General > Sharing. After a restart:

1. Run `ssh <you>@<the Mac>` and enter your Mac password. An SSH key doesn't work yet, because it is on the locked disk. The connection closes while the Mac opens the disk.
2. Sign in to the Mac with Screen Sharing. Unlocking over SSH isn't signing in, and Docker Desktop waits for that.

Reach the Mac by its address on your own network or through a VPN that doesn't run on the Mac itself. Tailscale on the Mac isn't running until the disk is open. `man apple_ssh_and_filevault` has Apple's description.

If you're restarting the Mac yourself, `sudo fdesetup authrestart` asks for the password beforehand and unlocks the disk once. *Not run for this guide.* You still have to sign in for Docker Desktop.

**A Linux server.** Enter the password at its screen when it starts. To do that over SSH, [Debian's guide](https://cryptsetup-team.pages.debian.net/cryptsetup/README.Debian.html#remotely-unlock-encrypted-rootfs) sets up a small SSH server that runs before the disk is open. *This was not tried for this guide.* Docker then starts the server by itself.

**A backup disk.** On a Mac, macOS asks for its password, and can remember it. On Linux, open and mount it again, then start the backups:

```sh
sudo cryptsetup open /dev/sdX backups
sudo mount /dev/mapper/backups /mnt/backups
docker compose restart backup
```
