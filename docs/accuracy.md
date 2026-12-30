# How accurate the transcripts are

`server/scripts/accuracy` plays hours of public speech to the engine in your settings and compares what it writes with what was said. It fails when the engine has become worse than it was. Use it **before a release**, and **with every change to an engine, the silence filter, the word list or the sound an engine gets**.

It runs on your own computer and never in GitHub Actions. No recording of yours is used.

```sh
server/scripts/accuracy
```

It needs [uv](https://docs.astral.sh/uv/). The first run downloads about 15 GB, mostly one archive of dinner parties that is read as it arrives and not kept. What stays is about 60 MB, in `~/.cache/wordfob/accuracy`, in `~/.cache/openlimitless/accuracy` if it is there from before, or in the folder `WORDFOB_ACCURACY_DIR` names. Later runs download nothing but the engine's own model. On a Mac Studio, 4 stretches at a time, everything takes about 30 minutes with Cohere Transcribe 2 Nano and 50 with Whisper `small`. With 2 at a time, Parakeet took 49 minutes.

## What it found

Cohere Transcribe 2 Nano, the default, Whisper `small` and Parakeet, with the settings in [Engines and vocabulary](transcription.md). Words wrong for every 100 said, so lower is better:

| | Cohere Nano | Whisper `small` | Parakeet |
| --- | --- | --- | --- |
| **Average, tuning** | **22.2** (20.4 to 24.1) | **30.7** (27.1 to 35.0) | **24.7** (22.7 to 26.8) |
| `worn` | 41.9 | 50.6 | 44.8 |
| `table` | 20.2 | 27.1 | 21.7 |
| `room` | 29.5 | 39.2 | 35.3 |
| `accents` | 9.2 | 23.6 | 10.7 |
| `terms` | 10.1 | 12.7 | 11.2 |
| **Average, held back** | **24.2** (20.2 to 27.8) | **31.1** (26.8 to 35.0) | **27.5** (22.8 to 31.5) |
| `held-worn` | 44.9 | 54.9 | 49.4 |
| `held-table` | 19.8 | 27.4 | 22.9 |
| `held-room` | 34.4 | 41.9 | 41.2 |
| `held-accents` | 10.4 | 17.5 | 11.5 |
| `held-terms` | 11.4 | 13.7 | 12.3 |

Cohere Nano gets fewer words wrong than Whisper: 8.5 fewer in 100 on the tuning sets (range 6.1 to 12.0) and 6.9 fewer on the held-back ones (6.2 to 7.8). Against Parakeet it is 2.5 fewer (2.0 to 3.1) and 3.3 fewer (2.5 to 3.9).

The large Cohere model has no saved result yet. It gets 20.6 words in 100 wrong on the tuning sets and 23.2 on the held-back ones, 1.6 and 1.0 fewer than Nano.

Whisper sometimes takes English for another language. It wrote most of the Nigerian conversation of `accents` in an Indian script. Without that one its `accents` would be 13.8.

**Names, once they are in the word list.** Nano and Parakeet get them from [a second listen](transcription.md#how-the-other-engines-get-your-names):

| Names right, without the list and with it | Cohere Nano | Whisper `small` | Parakeet |
| --- | --- | --- | --- |
| `people` | 70%, 96% | 61%, 100% | 64%, 95% |
| `held-people` | 82%, 98% | 76%, 98% | 72%, 94% |
| `terms` | 57%, 84% | 47%, 90% | 51%, 81% |
| `held-terms` | 54%, 88% | 48%, 86% | 47%, 84% |

**A list also puts names where nobody said them.** These are the names from a list of 40 that were written in an hour of conversation in which none of them came up:

| Wrong names an hour | Cohere Nano | Whisper `small` | Parakeet |
| --- | --- | --- | --- |
| Tuning, 3.1 hours | 0.3 | 1.9 | 0.3 |
| Held back, 1.7 hours | 0.6 | 4.2 | 0.0 |

The two groups have different names as well as different speech. Parakeet used to take names from its own beam search. It wrote 31 unspoken names on the tuning sets and 97 on the held-back ones, 61 of them Ulrich. With Whisper checking names instead, it wrote one on the tuning sets (Brayden for "bride") and none on the held-back ones.

| | Cohere Nano | Whisper `small` | Parakeet |
| --- | --- | --- | --- |
| Words written in 80 minutes without speech | 0 | 0 | 3 |
| Word starts within 0.2 seconds, in the four sets with times | 96% to 99% | 77% to 81% | 88% to 92% |
| Processor time for a minute of speech | 6 s, and 12 s with a word list | 15 s | 3 s, and 8 s with a word list |
| Most memory for a stretch of up to 5 minutes | 1.3 GB, and 2.3 GB with a word list | 1.8 GB | 2.5 GB, and 3.6 GB with a word list |

Speed and memory are from one thread of a Mac Studio. The times with a word list are for conversations. On speech full of names, Parakeet with the list took 14 to 28 seconds per minute.

### dots.scribe-mini, and people who talk at once

**By this check, [dots.scribe-mini](transcription.md#conversations) is as good as Cohere Nano and a little worse than Cohere large**, so Cohere stays the default. Counted voice by voice, it gets clearly fewer words wrong. The difference is in what happens to words that two people say at once.

The check lays all words along one row, in the order in which their lines begin, for every engine alike. dots.scribe-mini writes each person's words on lines of their own, so where two people talk at once its words are in another order than in the transcript it is compared with, and count as wrong. Cohere writes one line of words, and leaves many of the second person's out.

Counted voice by voice, a word is right if it is in the lines of one voice, in that voice's order. [meeteval](https://github.com/fgnt/meeteval)'s `greedy_orc_word_error_rate` does this. The strictest count, its `cp_word_error_rate`, takes a word as right only if the right person says it. For Cohere, both go by the speakers the server finds. Words wrong in 100, on stretches of up to 5 minutes:

| | dots.scribe-mini | Cohere large |
| --- | --- | --- |
| **As the check counts**: `worn`, `table`, `room` | 41.9, 19.8, 28.9 | 39.8, 18.2, 27.6 |
| **Voice by voice** | 32.9, 17.3, 21.2 | 40.8, 19.3, 29.6 |
| **And said by the right person** | 38.6, 20.5, 26.5 | 63.3, 24.6, 69.9 |

They go wrong in different ways. Voice by voice on `worn`, Cohere leaves out 28.7 words in 100 and changes 9.7. dots.scribe-mini leaves out 11.0 and changes 17.1.

This is what the check says of every set:

| Words wrong in 100 | dots.scribe-mini | Cohere large |
| --- | --- | --- |
| **Average, tuning** | **22.1** (20.1 to 24.4) | **20.6** (18.8 to 22.3) |
| `worn`, `table`, `room` | 41.9, 19.8, 28.9 | 39.8, 18.2, 27.6 |
| `accents` | 12.2 | 7.8 |
| `terms` | 7.7 | 9.3 |
| **Average, held back** | **23.9** (20.0 to 27.3) | **23.2** (19.2 to 26.8) |
| `held-worn`, `held-table`, `held-room` | 43.8, 18.6, 34.3 | 43.4, 19.1, 33.3 |
| `held-accents` | 12.7 | 9.7 |
| `held-terms` | 10.2 | 10.5 |

dots.scribe-mini gets 1.6 more words wrong in 100 than Cohere large on the tuning sets (range 0.7 to 2.4). On the held-back ones the 0.7 more may be chance (0.3 fewer to 1.8 more).

**People with an accent are understood better by Cohere large.** Names come out about as well with either. dots.scribe-mini gets 67% of `terms` right, and 89% with the word list. On `held-terms` it is 63% and 91%, on `people` 71% and 96%, and on `held-people` 80% and 99%. In 4.8 hours of conversation it wrote one name from the list that nobody said, and Cohere large wrote two.

Neither has a saved result, and nor do the counts by voice: the check does not make them.

### What evening out the loudness changed

Since [the server makes quiet voices louder](transcription.md#quiet-voices-are-made-louder-first), Whisper `small` gets 3.9 fewer words wrong in 100 on the tuning sets (range 0.5 to 8.3). On the held-back sets the 0.7 fewer may be chance (2.0 fewer to 0.4 more). Parakeet gets 1.6 fewer wrong on the tuning sets (0.8 to 2.4), and no clear change on the held-back ones.

It is not better everywhere. For Whisper, `accents` went from 19.9 to 23.6, nearly all of it in the Nigerian conversation, which it had begun in that script before too. `held-terms` with the word list went from 8.2 to 10.6, because it skipped words in a few short clips. With its old beam search, Parakeet wrote more listed names that nobody said, 10.0 an hour instead of 7.1 on the tuning sets, and three words instead of one in 80 minutes without speech.

## Use it

| To | Run |
| --- | --- |
| Check the default engine | `server/scripts/accuracy` |
| Check another | `WORDFOB_TRANSCRIBE_ENGINE=faster-whisper server/scripts/accuracy` |
| Try a setting while you work on it | `server/scripts/accuracy --only tuning` |
| See whether a new engine beats the default | `server/scripts/accuracy --against cohere-cohere-transcribe-2-0-nano` |
| Read what it heard | `server/scripts/accuracy --heard heard.json`. With a file that is there, it scores that one again and hears nothing |
| Go faster | `--workers 8`. Each uses one thread, and up to 2.5 GB of memory with Cohere Nano, 2 GB with Whisper `small`, 4 GB with Parakeet, or 6.5 GB with dots.scribe-mini |
| Keep a run as the baseline | `server/scripts/accuracy --save-baseline` |

The settings are the server's own, such as `WORDFOB_TRANSCRIBE_SIZE`, taken from the environment and not from `.env`. Do not edit the server's code during a run: every stretch starts a new process, which would load the edited code.

**It ends with an error** when, compared with the baseline:

- the average of either group is more than 0.5 points worse,
- any set is more than 2 points worse,
- any set has more than 3 points fewer names right, with the word list or without it,
- either group has more than 1 name an hour more that nobody said, or
- there are more words where nobody spoke.

Word times, speed and memory are shown beside those of the baseline and stop nothing. Speed is processor time, so it says little when it was measured on another computer.

The baselines are in `server/accuracy/baselines`, one for each engine except dots.scribe-mini, whose results are [below](#dotsscribe-mini-and-people-who-talk-at-once). **Save a new one only in the change that explains it**, and say in the pull request what moved. They hold counts, not words.

## What it plays

Everything is squeezed into the pendant's own format first: Opus at 16.4 kbit/s, 20 ms at a time in 41 bytes, one channel. The engine then gets it through the server's own code, 5 minutes at a time, as in the worker.

| Set | What it is | Tuning | Held back |
| --- | --- | --- | --- |
| `worn` | Dinner parties, through microphones the guests wore: [CHiME-6](https://huggingface.co/datasets/chimechallenge/chime6) | 71 min | 32 min |
| `table` | Meetings, through one microphone on the table: [AMI](https://groups.inf.ed.ac.uk/ami/corpus/) | 39 min | 20 min |
| `room` | Meetings, heard across the room: [NOTSOFAR-1](https://huggingface.co/datasets/microsoft/NOTSOFAR) | 41 min | 26 min |
| `accents` | Conversations in English with 8 accents, and 5 others held back: [EdAcc](https://huggingface.co/datasets/edinburghcstr/edacc) | 35 min | 22 min |
| `terms` | Computer voices saying rare names of companies, people and products: [ContextASR-Bench](https://huggingface.co/datasets/MrSupW/ContextASR-Bench) | 52 min | 21 min |
| `people` | 40 personal names said twice each in everyday sentences, by [Kokoro](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) voices with echo and noise. Other names and voices are held back | 6 min | 6 min |
| `silence` | Quiet, noise and music in which nobody speaks: [Hush-Bench](https://huggingface.co/datasets/udgamlabs/hush-bench) | 64 min | 16 min |

**The held-back sets are for confirming, not for choosing.** Pick a setting with `--only tuning`, and run everything once it is settled. A setting that helps only the tuning sets fits those recordings, not speech. The held-back `worn` minutes are other minutes of the same two dinners, so they have the same voices. The other held-back sets have other voices.

Each source is fixed to one version, by commit or by hash. `accuracy/sets.py` says which minutes are used, and `accuracy/names.tsv` what the voices say and how they pronounce it.

## Try it with your own voice

One more check goes by a page that you read aloud, because no public recording has your voice, your rooms and your pendant. It runs on your server, compares every engine there, and needs no download of speech.

1. See the page. It has everyday sentences, numbers, times and made-up names:

   ```sh
   docker compose exec worker wordfob read-aloud
   ```

2. Wear the pendant as you normally do and read the page aloud, at your normal pace. Read it once more with the TV on, within a few minutes, so that both are in one recording.
3. Once the recording has its transcript, name it by when it started, in the time zone of your server, or by its address in the web app:

   ```sh
   docker compose exec worker wordfob read-aloud "2026-12-24 15:54"
   ```

   It first says which recording it opened: when it started, in which time zone, and how long it is. That zone is `WORDFOB_TIME_ZONE` in `.env`. Without it, the command warns you and takes times in UTC, while the apps show local time, so the same time can name another recording. [The day](summaries.md#the-day) shows how to set it.

For each reading and each engine, it shows how many of every 100 words came out wrong, and how many of the page's 6 names were right. It then does the same with those names on a word list. Your own list is neither used nor changed. This example used a computer voice, the pendant's format and Whisper's smallest model, before Parakeet switched to the second listen:

```
Reading 1, from 0:00:16            wrong in 100  changed  missing  added  names right
cohere cohere-transcribe-2.0-nano           0.7        1        0      0       5 of 6
  with the names on the word list           0.0        0        0      0       6 of 6
faster-whisper tiny                         3.6        4        0      1       3 of 6
  with the names on the word list           2.2        2        0      1       4 of 6
parakeet parakeet-tdt-0.6b-v3               2.2        3        0      0       4 of 6
  with the names on the word list           2.2        3        0      0       4 of 6
```

**It opens only the recording you name, shows only its start, its length and counts, saves nothing and sends nothing.** It finds the page in that recording's transcript, and the engines hear those minutes and 10 seconds on either side.

- **An engine whose model is not on the server is left out**, and the check says so. With `--download` it gets the models first, up to 6.5 GB for all four, most of it for dots.scribe-mini. Whisper `small` also spells the names for Cohere Transcribe, Parakeet and dots.scribe-mini, so without it their results with a word list can be missing.
- **It is one short page.** One word more or less is 0.7 in 100, so a small difference between two engines says nothing.
- **A word you misread counts as wrong**, for every engine alike. So does what the TV says in the middle of the page, which is in the column `added`.
- "9:45", "9.45" and "nine forty-five" are the same here, and so are "March 3" and "March 3rd".

## How it counts

- **Words wrong** is the usual word error rate: words changed, missing or added, for every 100 said. Case, punctuation, spelling differences such as "colour" and fillers such as "um" do not count.
- **The average** gives `worn`, `table`, `room`, `accents` and `terms` the same weight.
- **The range** says how far the figure could move with other stretches of the same kind of speech. Two engines on the same stretches can be compared more closely than their ranges suggest. The line under the table does that.
- **`+list`** is the same set again, with a word list: in `terms` and `people` one that holds their names, and in the conversations the names of 40 people whom nobody there mentions.
- **Wrong names** are entries of the list that were written and never said. The figure beside each average is how many there were in an hour of conversation, so in `worn`, `table`, `room` and `accents`.
- **Word start** is how far a rightly heard word's time is from the one a person or an aligner gave it, in the sets that have such times.
- Whisper draws lots where it is unsure. The check fixes the draw, so the same code on the same computer gives the same words.

**These sets are hard on purpose**, and people talking at once count against every engine. One person speaking near the microphone comes out much better.

## What it cannot tell

- No set was recorded with a pendant. Only the format is the pendant's. [A page you read aloud](#try-it-with-your-own-voice) is.
- All of it is English.
- The voices in `terms` and `people` are computer-made.
- A Mac and a Linux computer round differently: the squeezed sound already differs a little, so words can too. How much has not been measured. Compare runs from the same kind of computer. The check says when the baseline came from another kind.
