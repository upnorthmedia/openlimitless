# Engines and vocabulary

The server turns speech into text itself, with one of four engines. You choose which one, and you can tell it the names and other words it should know. All of it runs on your server, and no engine sends anything to anyone after its model has downloaded.

## Choose an engine

| | Cohere Transcribe, unless you say otherwise | Whisper | Parakeet | dots.scribe-mini |
| --- | --- | --- | --- | --- |
| Line in `.env` | `WORDFOB_TRANSCRIBE_ENGINE=cohere` | `WORDFOB_TRANSCRIBE_ENGINE=faster-whisper` | `WORDFOB_TRANSCRIBE_ENGINE=parakeet` | `WORDFOB_TRANSCRIBE_ENGINE=dots-scribe` |
| Model | [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), or [the large one](#nano-or-large) | `small`, or the one `WORDFOB_TRANSCRIBE_MODEL` names | [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), always | [dots.scribe-mini](https://huggingface.co/dots-studio/dots.scribe-mini), always |
| Languages | [14](#languages) | About 100 | [25 European ones](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | English |
| Runs on | The CPU, or [an NVIDIA GPU through Vulkan](gpu.md#cohere-transcribe) | The CPU, or [an NVIDIA GPU through CUDA](gpu.md#whisper) | The CPU, also on a server with a GPU | The CPU, also on a server with a GPU |
| Download | About 530 MB | About 500 MB for `small` | About 670 MB | 5.3 GB, of which it keeps 3.1 GB |
| Words wrong in 100, on speech that is hard on purpose | 22 to 24 | 31 with `small` | 25 to 28 | 22 to 24, and [fewer in conversations if counted by voice](accuracy.md#dotsscribe-mini-and-people-who-talk-at-once) |
| Processor time for a minute of speech | 6 s, and 12 s with a [vocabulary](#tell-it-names) | 15 s with `small` | 3 s, and 8 s with a vocabulary | 75 s, and 12 to 20 s more with a vocabulary |
| Most memory for 5 minutes of speech | 1.3 GB, and 2.3 GB with a vocabulary | 1.8 GB with `small` | 2.5 GB, and 3.6 GB with a vocabulary | 5 to 6.4 GB, without a vocabulary |
| Reads your [list of names](#tell-it-names) | No, a step after it does | Yes | No, the same step does | No, the same step does |
| Tells speakers apart | No, [the server does](speakers.md) | No, the server does | No, the server does | [Yes](#conversations), also while they talk at once |
| Says which language it heard | No. `language` in the API is the one [you named](#languages), or null | Yes, or the one you named | No. `language` is null | Always English |
| Says how sure it is of a word | No. `p` is always 1 in the API | Yes | Yes | No. `p` is always 1 |

**Cohere Transcribe is the default because it gets the fewest words wrong**, and it is quicker than Whisper `small`. [How accurate the transcripts are](accuracy.md) has all the scores. They are for English. Nobody has compared the engines on a real pendant's recordings, or in another language. You can compare them on [a page you read aloud](accuracy.md#try-it-with-your-own-voice).

**A server that chose an engine keeps it.** That is one whose `.env` has a line for the engine or names a Whisper model, and one that starts with `compose.gpu.yaml`. To try Cohere Transcribe there, set `WORDFOB_TRANSCRIBE_ENGINE=cohere`.

After changing the line in `.env`:

```sh
docker compose up --detach --wait
```

New recordings use the engine you chose, and a transcript that was not finished starts over with it. Older ones keep their transcripts until you [ask for them again](#transcribe-older-recordings-again).

If an engine cannot start, recordings still appear and play, and everything else goes on. After 5 tries a transcript says why it failed, such as `The parakeet engine did not load`. Mend it, start the server again, and run `docker compose exec worker wordfob retry-transcripts`.

### Nano or large

`WORDFOB_TRANSCRIBE_SIZE=large` in `.env` takes the larger Cohere model instead of `nano`. When we chose between them, it got about 1 word fewer wrong in 100, took nearly 4 times the processor time and used 3.4 GB of memory where Nano used 1.7 GB. Its download is about 2.4 GB. It pays off mostly [on a GPU](gpu.md#cohere-transcribe).

### Conversations

**dots.scribe-mini was made for several people talking.** It writes what each of them says on lines of their own, also while they talk at once, so two lines can overlap. The other engines write one line of words, whoever says them, and what one person says under another's voice is lost or lands in the middle of the other's sentence.

On public recordings of people talking, more of its words stand under the person who said them: 38.6 words in 100 were wrong or under another person's name where people wore a microphone, against 63.3 with Cohere's large model and the server's own speakers. It leaves out far fewer words, and gets more of those it writes wrong. [Counted in one row, whoever says them](accuracy.md#dotsscribe-mini-and-people-who-talk-at-once), it is as good as Cohere Nano and a little worse than Cohere large.

Choose it if you record conversations in English and your server has the time and the memory for it. Three things to know:

- **It hears accents less well.** In conversations of people with an accent it got 12 to 13 words wrong in 100, and Cohere's large model 8 to 10.
- **It writes English only.** The model also knows Chinese, and over a noise it can write a word of it that nobody said. So the server drops every word in another script, and accents stay. `WORDFOB_TRANSCRIBE_LANGUAGE` can be `en` or left out.
- **Give it more than one processor thread.** With one, it takes longer to write a conversation down than the conversation took. In Docker on a Mac Studio, four threads wrote 10 minutes of a meeting in under 5. `OMP_NUM_THREADS=4` in `.env` sets that.

The first time, the worker downloads 4.7 GB and makes a file of 2.5 GB from it, which needs 7.2 GB of room on the disk. It also downloads Cohere Nano, 530 MB, for [what the model does not get through](#dotsscribe-mini). Until that is done, recordings wait.

It needs a processor with AVX2, if it is from Intel or AMD, or with the dot product instructions of ARM, which a Raspberry Pi 5 has and a Raspberry Pi 4 does not. On one without them the transcript says so, as the reason it failed.

### Languages

Cohere Transcribe writes Arabic, Chinese, Dutch, English, French, German, Greek, Italian, Japanese, Korean, Polish, Portuguese, Spanish and Vietnamese. **If you speak another language, choose Whisper**, or Parakeet if it is one of [its 25](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3). Cohere Transcribe would write something in one of its own.

It works out the language of each piece of speech, up to 30 seconds, by itself. Now and then it mistakes a word or two for another language: in 6 hours of English that happened to four pieces, each of about 3 seconds or less. If everyone speaks one language, name it in `.env`:

```sh
WORDFOB_TRANSCRIBE_LANGUAGE=en
```

The codes are `ar`, `de`, `el`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pl`, `pt`, `vi` and `zh`. What anybody says in another language then comes out wrong. Whisper follows the same line and has more codes. Parakeet ignores it, but Whisper uses it when checking names after Parakeet. dots.scribe-mini writes nothing but English, and does not start with another code.

## Tell it names

An engine writes the words it knows. A name it does not know comes out as something that sounds like it: Whisper and Parakeet heard the made-up name Tavrin as "Tavern" or "Taverin", and got it right once it was in the list.

In the iPhone app, open Settings, then Word list. Or on the server:

```sh
docker compose exec worker wordfob vocabulary add Tavrin "Oskeva Lane" Kubernetes
docker compose exec worker wordfob vocabulary remove Kubernetes
docker compose exec worker wordfob vocabulary list
```

It is one list, also at `/v1/vocabulary` in [the API](api/README.md). It counts for recordings transcribed from then on, and for what is new in one that is still growing.

- **Put in what comes out wrong**, spelled as you want to read it. Words that already come out right do not need it.
- **At most 40 entries**, of up to 50 characters. Whisper reads only about 220 tokens of the list, which is 40 short names. If yours are long, it leaves out the last ones, so put the important ones first.
- **A name that sounds like an everyday word can take its place.** With Kofi in the list, Whisper wrote "remember to buy Kofi" for coffee. If a name turns up where nobody said it, take it off the list.
- **A long list also puts names where nobody said them.** With 40 names, Whisper `small` wrote 2 to 4 of them an hour in conversations in which none came up, while Parakeet and Cohere Transcribe each wrote less than one an hour. [The accuracy page](accuracy.md#what-it-found) has the figures. Leave out names you can do without.

How much it helps, with 40 names of people, each said twice by computer voices:

| | Right without the list | Right with it |
| --- | --- | --- |
| Cohere Transcribe 2 Nano | 82% | 98% |
| Whisper `small` | 76% | 98% |
| Parakeet | 72% | 94% |

### How the other engines get your names

Whisper reads the list itself. For Cohere Transcribe, Parakeet and dots.scribe-mini the server adds a step: it looks for words that sound like an entry, lets Whisper `small` hear only those moments again with the list, and takes the entry only where Whisper wrote it at that moment. No other word changes, none is added or left out, and word times stay.

- **It adds nothing without a list.** Whisper is downloaded and loaded only once something sounds like an entry. That is another 500 MB to download and about 1 GB more memory. With Cohere Nano and 40 names on the list, the step took 5 seconds of processor time for each minute of conversation, on top of the 6 the engine needs.
- **It goes by English.** How a name sounds and which words are everyday ones are both judged by English, and it has been tried on nothing else.
- **It skips an entry with fewer than 3 letters from A to Z**, such as `C#` or a name in Chinese. Accents do not count: "Jose" can become "José".
- **It is weaker with names of companies and products** than Whisper is by itself: it got 81% to 84% right with Parakeet, 84% to 88% with Cohere Nano and 86% to 90% with Whisper `small` alone.
- **It is careful with everyday words.** With Kofi on the list, "coffee" stays, and so does "garden" with Gard. In return, a name that the engine wrote as an everyday word may stay wrong.

## Correct what was heard

In the iPhone app and the web app, open a recording and press **Correct words**. On the iPhone that is in the **More** menu, the three dots at the top. Press a wrong word, write the right one and save. If the same wrong word is in other lines of the recording, the app offers to correct those too. **Undo** brings back what was heard.

A recording's title is corrected the same way, and the model never writes over yours.

The server keeps both, what it heard and what you wrote. Search, summaries, answers, tools and exports use your words, and pressing a word still plays it.

A correction belongs to a moment in the audio. When the recording gets a new transcript, or grows, the server puts each one back where it finds that moment. If the new transcript has other words there, the correction is listed above the transcript, and you correct the new words or remove it. None is dropped without saying so.

Deleting a recording deletes its corrections too. If you delete only a part of one, the title you wrote for the whole goes with that part, and what you corrected in the rest stays. Undo that and the title is back. If you gave the rest another title meanwhile, the recording gets one of the two, usually the one for the whole, and the other is listed above the transcript.

A correction counts for its own recording. For a name that is heard wrong again and again, [add it to the list](#tell-it-names).

## Recordings that are still growing

While you still record, the server gets the beginning first. Each time more of it arrives, the words you have stay, and search finds them, until the server has transcribed the rest. It goes on from the last finished part of about 5 minutes. If that fails, the words stay and the app says so.

Only when pages from the middle arrive late does the transcript go until the new one is ready, because the words after them would be at the wrong time.

## Transcribe older recordings again

After changing the engine or the list, ask for the ones you want:

```sh
docker compose exec worker wordfob transcribe-again --since 2026-12-24
docker compose exec worker wordfob transcribe-again --all
```

For one recording, open it in the iPhone app and choose Transcribe again from the More menu at the top. The API has it as `POST /v1/recordings/{id}/transcript`.

Each recording keeps the transcript it has until the new one is done. If the new one fails, the old one stays and the API says why. [What you corrected](#correct-what-was-heard) stays corrected. New recordings come first, so asking for all of them does not hold up today's. Speakers are worked out again and people you named are recognized by their voice, and the summary is written again if you use a model for that.

## Quiet voices are made louder first

Before an engine listens, the server evens out how loud the recording is, so that somebody across the table counts as much as you. It does this with every engine, on a copy: the recording you keep and play stays as it was.

It matters because the server skips what does not sound like speech, and faint voices used to be skipped with it. On microphones worn at dinner parties, which are most like a pendant, Cohere Transcribe got 42 of every 100 words wrong with it and 48 without, and Whisper `small` 51 and 57.

## Silence costs almost nothing

Every engine gets only the parts with speech, and the rest is skipped. Finding them takes about a tenth of a second for each minute. This is what it saves with Whisper `small`, on one thread:

| Recording | Processor time without skipping | With |
| --- | --- | --- |
| 57 s of simulated speech, no pauses | 14.9 s | 15.0 s |
| The same speech with 4 minutes of quiet in between | 38.9 s | 15.1 s |
| 1 minute of quiet | 53 s | 2.6 s |

A recording of only quiet is the worst case without skipping, because Whisper tries again and again to hear something. The words were the same either way. The quiet was computer-made: a room with a fan or a television in it saves less. Cohere Transcribe needs the skipping too. Without it, and with the language named, it wrote "I'm gonna go ahead and do this." over and over in 18 of 41 half minutes of quiet. With it, it wrote nothing.

## Add another engine

An engine is a class with a `name`, a `model`, a `reads_vocabulary` and a `transcribe` that takes samples and the vocabulary and returns segments with word times. With `reads_vocabulary = False` it is never given the list, and [the step above](#how-the-other-engines-get-your-names) sees to the names. One that tells voices apart gives each segment its `voice`, and the server [joins those](speakers.md#with-dotsscribe-mini) from part to part. One that took long and would again sets `is_final`, and the server keeps that part when the recording grows. `server/src/wordfob/recordings/engine.py` has the few lines it has to fit and the list of engines, and nothing else in the server changes. `parakeet.py` beside it is an example.

A cloud engine fits the same way, but there is none. It would send your recordings' audio to a company, so it has to stay off until somebody chooses it, and say so.

## Why the engines are run this way

### Cohere Transcribe

[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) (MIT) runs an 8-bit copy of Cohere's model, [Nano](https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf) or [large](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf), both Apache 2.0 and each fixed to one version.

- **It hears a piece of up to 30 seconds at a time.** If the text of one breaks off, or repeats the same words 8 times in a row, the server cuts the piece where it is quietest near the middle and lets it hear both halves again, up to three times over. In 6 hours of public speech none broke off, and one repeated itself: where people talked at once, it wrote "no" 14 times, and in the halves it heard "No, a new topic."
- **A piece under 4 seconds is heard three times**: as it is, and with both ends moved out and in by up to 0.3 seconds, because what the model writes for so little sound can change with where it is cut. The words two of them share are kept, and without such words the first, so none are lost. This makes a short line only a little steadier, not certainly right: on 50 short pieces of public speech, each cut 8 slightly different ways, 35 in 100 answers still differed from the usual one, where one hearing gave 38.
- **Chinese and Japanese are heard twice**, unless `.env` names the language. Only with the language given does the model say when each character was spoken.

### dots.scribe-mini

[speech.cpp](https://github.com/nyosegawa/speech.cpp) (MIT) runs an 8-bit copy of [the model](https://huggingface.co/dots-studio/dots.scribe-mini) (Apache 2.0). Both are new, and neither is ready made: no release of speech.cpp can run this model yet, and nobody publishes the copy.

- **The runner is built from one commit.** That is in a branch of [a fork](https://github.com/nemoramo/speech.cpp), which adds the model. The image has it. `server/scripts/speech-runner` names the commit and builds it, so nothing else can come in its place.
- **The copy is made on your server** from the four files its maker publishes, each checked by its SHA-256 hash. A file with another hash is refused, and the transcript says so.
- **It hears 5 minutes at once**, and up to 6 at the end of a recording, without the silences. In long silences it wrote words that nobody said, so nothing is played to it where nobody speaks, and nothing at all of a part in which no letter can be made out, such as a tune. That costs about 1 word in 100 in conversations. If its answer breaks off or makes no sense as lines, the server cuts the sound where it is quietest near the middle and lets it hear both halves, up to three times over.
- **What it does not get through, Cohere Nano hears.** That is a stretch whose halves break off too, usually of less than a minute. The rest of the recording keeps the words of dots.scribe-mini. Cohere Nano does not tell speakers apart, so the server goes by how each of its sentences sounds, and leaves one without a speaker if it sounds like nobody else there. The worker's log says how many seconds it was. If Cohere Nano fails too, so does the transcript, and [the one from before stays](#transcribe-older-recordings-again), because half of what was said would look like all of it. It fails at once, without the usual 5 tries, because each would take minutes.
- **It tries such a stretch once.** The words of that part are kept also if it was the end of a recording that is still growing, and what comes later is heard as the next part. Ask for the transcript again to have all of it tried once more.
- **It cannot write without end.** Now and then it says one thing over and over, and one answer could then take half an hour while new recordings waited. So an answer is cut short at 30 tokens for each second of sound, and 250 more. The busiest of the public conversations took 24 a second. The server then hears the halves as above. Once it has heard twice the length of the sound in vain, it cuts no more and hears each piece that is left once.
- **What it writes for two voices at once is kept once.** Over a TV it now and then wrote what one person said a second time for another voice, in nearly the same words. Where at least 4 words, and three in four of a line, are the same at the same time, the longer line stays. That took out 4 of 2,923 lines of public speech.
- **It gives a time for each line, not for each word.** [wav2vec2-base-960h](https://huggingface.co/facebook/wav2vec2-base-960h) (Apache 2.0, in [an int8 copy](https://huggingface.co/Xenova/wav2vec2-base-960h) of 95 MB) hears which letter sounds when, and the server lays the words along that. In public meetings, half of the words began within 0.04 seconds of where they were said, and 87 to 90 in 100 within 0.2.
- **It says who speaks**, and [the server joins that](speakers.md#with-dotsscribe-mini) from part to part.

To run the server without Docker, build the runner and say where it is:

```sh
server/scripts/speech-runner ~/speech
export WORDFOB_SPEECH_LIBRARY=~/speech/libspeech.dylib   # libspeech.so on Linux
```

### Parakeet

[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) runs [an int8 copy](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8) of NVIDIA's model ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), fixed to one version.

sherpa-onnx takes a vocabulary only with its beam search. That search left out whole sentences in a meeting, once 17 seconds of speech. Even taking its version only where it added a listed name and kept nearly as many tokens, it wrote 97 names nobody said in 1.7 hours of conversation. The server now uses plain decoding throughout and checks names afterwards.

### Whisper

Whisper had a fault of the same kind. It reads the vocabulary as text that came before the recording, and after a list without a full stop at its end it skipped up to 30 seconds of speech at a time. With one list of 20 names, more than half of the words were wrong. The list now ends in a full stop, and with six lists of 20 or 40 names the words wrong stayed between 21% and 24%, against 21% without one.
