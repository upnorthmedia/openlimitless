# How accurate the transcripts are

`server/scripts/accuracy` plays hours of public speech to the engine in your settings and compares what it writes with what was said. It fails when the engine has become worse than it was. Use it **before a release**, and **with every change to an engine, the silence filter, the word list or the sound an engine gets**.

It runs on your own computer and never in GitHub Actions. No recording of yours is used.

```sh
server/scripts/accuracy
```

It needs [uv](https://docs.astral.sh/uv/). The first run downloads about 15 GB, mostly one archive of dinner parties that is read as it arrives and not kept. What stays is about 60 MB, in `~/.cache/openlimitless/accuracy` or the folder `OPENLIMITLESS_ACCURACY_DIR` names. Later runs download nothing but the engine's own model. On a Mac Studio, everything takes about 50 minutes with Whisper `small`, 4 stretches at a time, and 25 with Parakeet, 3 at a time.

## What it found

Whisper `small`, the default, and Parakeet, as they were on December 26, 2026. Words wrong for every 100 said, so lower is better:

| | Whisper `small` | Parakeet |
| --- | --- | --- |
| **Average, tuning** | **34.5** (29.9 to 39.6) | **26.3** (23.9 to 28.6) |
| `worn` | 57.2 | 50.0 |
| `table` | 43.3 | 23.0 |
| `room` | 39.4 | 36.5 |
| `accents` | 19.9 | 11.0 |
| `terms` | 12.9 | 11.0 |
| **Average, held back** | **31.8** (27.0 to 35.9) | **27.9** (23.0 to 32.1) |
| `held-worn` | 60.8 | 52.3 |
| `held-table` | 27.7 | 22.5 |
| `held-room` | 40.6 | 40.5 |
| `held-accents` | 16.5 | 11.6 |
| `held-terms` | 13.2 | 12.5 |

Parakeet gets fewer words wrong: 8.2 fewer in 100 on the tuning sets (range 4.8 to 12.9) and 3.9 fewer on the held-back ones (2.4 to 5.9).

Whisper sometimes takes English for another language. It wrote Welsh for both stretches of one `table` meeting, recorded in Edinburgh, and began the Nigerian conversation of `accents` in an Indian script. Without these three stretches its `table` would be 28.8 and its `accents` 13.1.

**Whisper is much better at names once they are in the word list:**

| Names right, without the list and with it | Whisper `small` | Parakeet |
| --- | --- | --- |
| `people` | 62%, 100% | 66%, 82% |
| `held-people` | 79%, 96% | 72%, 84% |
| `terms` | 46%, 89% | 51%, 58% |
| `held-terms` | 49%, 85% | 46%, 56% |

**A list also puts names where nobody said them.** These are the names from a list of 40 that were written in an hour of conversation in which none of them came up:

| Wrong names an hour | Whisper `small` | Parakeet |
| --- | --- | --- |
| Tuning, 3.1 hours | 8.0 | 7.1 |
| Held back, 1.7 hours | 4.2 | 57.7 |

The two groups have other names on the list as well as other speech. Nearly all of Parakeet's 96 held-back ones are the same few names, such as Ulrich and Natalia. An engine that cannot read a list gets its names from [a step of its own](transcription.md#after-an-engine-that-cannot-read-a-list), which wrote none.

| | Whisper `small` | Parakeet |
| --- | --- | --- |
| Words written in 80 minutes without speech | 0 | 1 |
| Word starts within 0.2 seconds, in the four sets with times | 78% to 81% | 88% to 92% |
| Processor time for a minute of speech | 17 s | 3 s, and 7 s with a word list |
| Most memory for a stretch of up to 5 minutes | 1.8 GB | 2.5 GB, and 4.3 GB with a word list |

Speed and memory are from one thread of a Mac Studio.

## Use it

| To | Run |
| --- | --- |
| Check the default engine | `server/scripts/accuracy` |
| Check another | `OPENLIMITLESS_TRANSCRIBE_ENGINE=parakeet server/scripts/accuracy` |
| Try a setting while you work on it | `server/scripts/accuracy --only tuning` |
| See whether a new engine beats the default | `server/scripts/accuracy --against faster-whisper-small` |
| Read what it heard | `server/scripts/accuracy --heard heard.json`. With a file that is there, it scores that one again and hears nothing |
| Go faster | `--workers 8`. Each uses one thread, and up to 2 GB of memory with Whisper `small`, or 4.5 GB with Parakeet |
| Keep a run as the baseline | `server/scripts/accuracy --save-baseline` |

The settings are the server's own, such as `OPENLIMITLESS_TRANSCRIBE_MODEL`, taken from the environment and not from `.env`. Do not edit the server's code during a run: every stretch starts a new process, which would load the edited code.

**It ends with an error** when, compared with the baseline:

- the average of either group is more than 0.5 points worse,
- any set is more than 2 points worse,
- any set has more than 3 points fewer names right, with the word list or without it,
- either group has more than 1 name an hour more that nobody said, or
- there are more words where nobody spoke.

Word times, speed and memory are shown beside those of the baseline and stop nothing. Speed is processor time, so it says little when it was measured on another computer.

The baselines are in `server/accuracy/baselines`, one for each engine. **Save a new one only in the change that explains it**, and say in the pull request what moved. They hold counts, not words.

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

- No set was recorded with a pendant. Only the format is the pendant's.
- All of it is English.
- The voices in `terms` and `people` are computer-made.
- A Mac and a Linux computer round differently: the squeezed sound already differs a little, so words can too. How much has not been measured. Compare runs from the same kind of computer. The check says when the baseline came from another kind.
