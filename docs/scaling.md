# Run more workers, or keep audio in a bucket

One worker and the server's own disk are enough for one pendant. Both of these are optional.

## Run more workers

A worker turns pages into recordings and speech into text. To run three:

```sh
docker compose up --detach --wait --scale worker=3
```

They take jobs from the same queue in Postgres, and no two take the same one. More workers help when several recordings wait, such as after a first upload. One recording is still transcribed by one worker at a time.

- **The number is not remembered.** A later `docker compose up` without `--scale worker=3` goes back to one, so give it each time, after an update or a restore too.
- **Each worker loads its own models.** With the default ones, allow at least 2 GB of memory for each, and 3 GB with a [word list](transcription.md#tell-it-names). [Other engines](transcription.md#choose-an-engine) can need more.
- **They share the processor.** Each uses one thread to recognize speech unless `OMP_NUM_THREADS` says otherwise. More workers help most on a computer with cores to spare.
- With a GPU, each worker takes its own share of the GPU's memory. Running more than one there has not been tried.

`docker compose ps worker` lists them, and `docker compose logs worker` shows which one did what.

## Keep audio in an S3-compatible bucket

The server makes a playable audio file for each recording. By default these are on its own disk. They can go in a bucket instead, at Amazon S3 or any store that speaks the same way, such as one you run yourself.

Only these files move. Pages, transcripts and everything else stay in Postgres, and the audio files can always be made again from the pages.

**The server does not encrypt what it puts in the bucket.** Whoever can read the bucket can hear your recordings. Keep it private, and use `https` unless the store is on the server's computer or your own network.

1. Make a bucket, and a key that may list, read, write and delete in it. It also needs the rights to see and delete old versions, or no recording you delete can be called erased: at Amazon S3 these are `s3:GetBucketVersioning`, `s3:ListBucketVersions` and `s3:DeleteObjectVersion`.
2. Add these lines to `.env`:

   ```sh
   WORDFOB_AUDIO_STORAGE=s3
   WORDFOB_S3_BUCKET=wordfob
   WORDFOB_S3_ACCESS_KEY_ID=your-key-id
   WORDFOB_S3_SECRET_ACCESS_KEY=your-secret-key
   # Leave these two out for Amazon S3 in us-east-1.
   WORDFOB_S3_ENDPOINT=https://s3.example.com
   WORDFOB_S3_REGION=us-east-1
   ```

3. Start it again:

   ```sh
   docker compose up --detach --wait
   ```

| Setting | What it is | Without it |
| --- | --- | --- |
| `WORDFOB_AUDIO_STORAGE` | `local` for the server's disk, or `s3` for a bucket | `local` |
| `WORDFOB_S3_BUCKET` | The bucket's name. It has to exist. | The server does not start |
| `WORDFOB_S3_ACCESS_KEY_ID`, `WORDFOB_S3_SECRET_ACCESS_KEY` | The key. The server takes it from here and nowhere else. | The server does not start |
| `WORDFOB_S3_ENDPOINT` | The store's address, for one that is not Amazon S3. A store on the server's own computer is at `http://host.docker.internal:<port>`. | Amazon S3 |
| `WORDFOB_S3_REGION` | The bucket's region | `us-east-1` |

Phones never talk to the store. They ask the server for audio as before, and it reads the bucket.

### What happens to audio the server already has

Nothing is copied. A recording's file is made again in the new place when somebody plays it, or when more pages arrive from that pendant. The old files stay where they were, and you can delete them.

When you [delete a recording](backups.md#recordings-you-deleted), its file is erased from both places, as long as the bucket's settings are still in `.env`. If you take them out, delete what is in the bucket yourself.

To go back to the server's disk, remove the line with `WORDFOB_AUDIO_STORAGE` from `.env`, and the one with `OPENLIMITLESS_AUDIO_STORAGE` if there is one from before the server was called Wordfob. Then run `docker compose up --detach --wait`. It works the same way.

`docker compose down --volumes` deletes the server's data but not what is in the bucket. Delete that there too if you are removing the server.

### When the bucket cannot be reached

Recordings still appear, with their transcripts and search, because those come from the pages. Playing one fails until the bucket is back. `docker compose logs api worker` says why, such as `The bucket refused GetObject: AccessDenied`.

A recording you deleted is not called erased until its file is gone from the bucket. The server tries again, every hour in the end, for as long as that takes.

A bucket can be set to keep old versions of its files. The server erases those of a deleted recording too, and looks afterwards that none is left. If the store refuses to say, the recording stays at `erasing`, and `docker compose logs worker` says `The bucket refused ListObjectVersions: AccessDenied`. Give the key the rights above, and the next try finishes it. Cloudflare R2 has no old versions, so there it needs nothing. If another store has no way at all to say whether a bucket keeps them, it can't be told that they are gone, and what you delete stays at `erasing`.
