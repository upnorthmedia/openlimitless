# Engines and vocabulary

The server turns speech into text itself, with one of two engines. You choose which one, and you can tell it the names and other words it should know. All of it runs on your server, and neither engine sends anything to anyone after its model has downloaded.

## Choose an engine

| | Whisper, unless you say otherwise | Parakeet |
| --- | --- | --- |
| Line in `.env` | `OPENLIMITLESS_TRANSCRIBE_ENGINE=faster-whisper` | `OPENLIMITLESS_TRANSCRIBE_ENGINE=parakeet` |
| Model | `small`, or the one `OPENLIMITLESS_TRANSCRIBE_MODEL` names | [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), always |
| Languages | About 100 | [25 European ones](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) |
| Runs on | The CPU or an NVIDIA GPU | The CPU, also on a server with a GPU |
| Download | About 500 MB for `small` | About 670 MB |
| Memory the worker took at most | 1.4 GB with `small` | 1.8 GB, and 2.7 GB with a vocabulary |
| Says which language it heard | Yes | No. `language` is null in the API |

**Parakeet is worth a try if you speak a European language and have the memory.** In 8 minutes of a public meeting it got a third fewer words wrong than Whisper `small`, for a quarter of the computing:

| | Words wrong | Processor time |
| --- | --- | --- |
| Whisper `tiny` | 31% | 15 s |
| Whisper `small` | 24% | 84 s |
| Parakeet | 16% | 21 s |

That is one meeting of the [AMI corpus](https://groups.inf.ed.ac.uk/ami/corpus/), ES2004a, with four people speaking English, on one thread of a Mac Studio. The audio was first squeezed into the kind the pendant sends. Both engines got all of the simulated pendant's clear speech right. **Nobody has compared them on a real pendant's recordings**, or in another language. The memory was measured in Docker, on four minutes of the same meeting, and includes the models for speakers and search.

On 4 hours of harder speech, Parakeet got 26 of every 100 words wrong and Whisper `small` 34. **With a list of names, Whisper is the better one at those**: it got all 80 personal names right, and Parakeet 66. [How accurate the transcripts are](accuracy.md) has all the scores.

After changing the line in `.env`:

```sh
docker compose up --detach --wait
```

New recordings use the engine you chose. Older ones keep their transcripts until you [ask for them again](#transcribe-older-recordings-again).

If an engine cannot start, recordings still appear and play, and everything else goes on. After 5 tries a transcript says why it failed, such as `The parakeet engine did not load`. Mend it, start the server again, and run `docker compose exec worker openlimitless retry-transcripts`.

## Tell it names

An engine writes the words it knows. A name it does not know comes out as something that sounds like it: both engines heard the made-up name Tavrin as "Tavern" or "Taverin", and got it right once it was in the list.

In the iPhone app, open Settings, then Word list. Or on the server:

```sh
docker compose exec worker openlimitless vocabulary add Tavrin "Oskeva Lane" Kubernetes
docker compose exec worker openlimitless vocabulary remove Kubernetes
docker compose exec worker openlimitless vocabulary list
```

It is one list, also at `/v1/vocabulary` in [the API](api/README.md). It counts for recordings transcribed from then on, and for what is new in one that is still growing.

- **Put in what comes out wrong**, spelled as you want to read it. Words that already come out right do not need it.
- **At most 40 entries**, of up to 50 characters. Whisper reads only about 220 tokens of the list, which is 40 short names. If yours are long, it leaves out the last ones, so put the important ones first.
- **A name that sounds like an everyday word can take its place.** With Kofi in the list, Whisper wrote "remember to buy Kofi" for coffee. If a name turns up where nobody said it, take it off the list.
- **A long list also puts names where nobody said them.** With 40 names, Whisper `small` wrote 4 to 8 of them an hour in conversations in which none came up, and Parakeet 7 to 58. [The accuracy page](accuracy.md#what-it-found) has the figures. Leave out names you can do without.

How much it helps, with made-up names said by computer voices:

| | Right without the list | Right with it |
| --- | --- | --- |
| Whisper `small` | 7 of 16 | 16 of 16 |
| Parakeet | 22 of 48 | 41 of 48 |

Parakeet takes a name from the list only when it nearly heard it. It skips an entry with a letter or sign it cannot write, such as `C#` or a name in Chinese. With a list it listens to everything twice, so it takes about two and a half times as long.

### After an engine that cannot read a list

Whisper and Parakeet both read the list themselves. Some engines cannot, and for those the server adds a step of its own: it looks for words that sound like an entry, lets Whisper `small` hear only those moments again with the list, and takes the entry only where Whisper wrote it at that moment. No other word changes, none is added or left out, and word times stay. **No engine you can choose today needs this step.** It is there for the next one.

It was tried with [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), on names and computer voices that nobody had tuned it on:

| | Without the step | With it |
| --- | --- | --- |
| Personal names right | 66 of 80 | 79 of 80 |
| Names of companies, people and products right | 54% | 89% |
| Listed names written in 1.7 hours of conversation in which nobody said them | 0 | 0 |

- **It adds nothing without a list.** Whisper is loaded only once something sounds like an entry. Then it takes about 1 GB more memory. In conversation, with 40 names on the list, the step added 3 to 4 seconds of processor time for each minute, to the 6 the engine needed.
- **It goes by English.** How a name sounds and which words are everyday ones are both judged by English, and it has been tried on nothing else.
- **It skips an entry with fewer than 3 letters from A to Z**, such as `C#` or a name in Chinese. Accents do not count: "Jose" can become "José".
- **It is careful with everyday words.** With Kofi on the list, "coffee" stays, and so does "garden" with Gard. In return, a name that the engine wrote as an everyday word may stay wrong.

## Transcribe older recordings again

After changing the engine or the list, ask for the ones you want:

```sh
docker compose exec worker openlimitless transcribe-again --since 2026-12-24
docker compose exec worker openlimitless transcribe-again --all
```

For one recording, open it in the iPhone app and choose Transcribe again from the More menu at the top. The API has it as `POST /v1/recordings/{id}/transcript`.

Each recording keeps the transcript it has until the new one is done. If the new one fails, the old one stays and the API says why. New recordings come first, so asking for all of them does not hold up today's. Speakers are worked out again and people you named are recognized by their voice, and the summary is written again if you use a model for that.

## Silence costs almost nothing

Both engines first look for speech and skip the rest. Finding it takes about a tenth of a second for each minute. This is what it saves with Whisper `small`, on one thread:

| Recording | Processor time without skipping | With |
| --- | --- | --- |
| 57 s of simulated speech, no pauses | 14.9 s | 15.0 s |
| The same speech with 4 minutes of quiet in between | 38.9 s | 15.1 s |
| 1 minute of quiet | 53 s | 2.6 s |

A recording of only quiet is the worst case without skipping, because Whisper tries again and again to hear something. The words were the same either way. The quiet was computer-made: a room with a fan or a television in it saves less.

## Add another engine

An engine is a class with a `name`, a `model`, a `reads_vocabulary` and a `transcribe` that takes samples and the vocabulary and returns segments with word times. With `reads_vocabulary = False` it is never given the list, and [the step above](#after-an-engine-that-cannot-read-a-list) sees to the names. `server/src/openlimitless/recordings/engine.py` has the few lines it has to fit and the list of engines, and nothing else in the server changes. `parakeet.py` beside it is an example.

A cloud engine fits the same way, but there is none. It would send your recordings' audio to a company, so it has to stay off until somebody chooses it, and say so.

## Why Parakeet is run this way

[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) runs [an int8 copy](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8) of NVIDIA's model ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), fixed to one version.

sherpa-onnx takes a vocabulary only with its beam search, and in the meeting that search left out whole sentences, once 17 seconds of speech, with a vocabulary or without. It got 24% and 25% of the words wrong where plain decoding got 15% and 19%. So the server always listens with plain decoding. It takes the beam search's version of a stretch only if that adds an entry from the list and leaves nothing out.

Whisper had a fault of the same kind. It reads the vocabulary as text that came before the recording, and after a list without a full stop at its end it skipped up to 30 seconds of speech at a time. With one list of 20 names, more than half of the words were wrong. The list now ends in a full stop, and with six lists of 20 or 40 names the words wrong stayed between 21% and 24%, against 21% without one.
