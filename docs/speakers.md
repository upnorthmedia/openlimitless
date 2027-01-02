# Speakers

A transcript appears first. Then the worker works out who said each line, and cuts a line where the speaker changes. The [engine dots.scribe-mini](#with-dotsscribe-mini) tells the speakers apart itself. Until somebody says who they are, speakers are "Speaker 1", "Speaker 2" and so on, in the order they first speak.

Say once who a speaker is, and the server puts that name wherever it hears the same voice: in recordings it already has and in later ones. A question such as "What did Sam say yesterday?" is then [answered from Sam's lines](summaries.md#questions). In the iPhone app, open "Transcript" and press "Speaker 1" beside what they said. At the largest text sizes it stands above the words, as it does in the web app. Then type the name. `docs/api/openapi.yaml` describes the calls for your own tools.

All of it runs on your server's processor, without a GPU, a key or an account. The first recording downloads two models from Hugging Face, 33 MB together. After that this part sends nothing to anyone. If you ask questions with a [hosted model](summaries.md#a-hosted-model-with-your-own-key), it is sent the names of the people whose lines it reads.

## What to expect

It gets most of a clear conversation right, and it makes mistakes. Read a label as a good guess.

This was measured on six recordings of public meetings from the [AMI corpus](https://groups.inf.ed.ac.uk/ami/corpus/), 14 to 39 minutes long, with four people each. They came from microphones worn on the chest or standing on the table, and were first squeezed into the kind of audio the pendant sends.

| Recording | Right speaker, while one person speaks | Diarization error rate | Speakers found, of 4 |
| --- | --- | --- | --- |
| ES2004a, chest | 92% | 30% | 4 |
| IS1009a, chest | 96% | 24% | 4 |
| ES2004b, chest | 97% | 21% | 5 |
| ES2004b, table | 98% | 17% | 5 |
| IS1009b, chest | 97% | 15% | 5 |
| IS1009c, chest | 98% | 11% | 4 |

The first number covers the speech the server noticed. The error rate is the stricter one that research uses, with no allowance at the edges of a turn. It also counts speech that was missed, and people talking at once, where a line can have only one speaker.

What goes wrong:

- One person can come out as two speakers. Give both the same name.
- Two people who sound alike can come out as one.
- Somebody who says only a few words is given to the speaker they resemble most, or to nobody.
- When people talk over each other, the line goes to one of them. With dots.scribe-mini each has a line.
- Labels differ most from the truth in short recordings with many people, as in the first two rows.
- In a long recording with a TV, somebody's name can also be on lines of the TV or of other people. [Several hours with a TV](#several-hours-with-a-tv) shows how many. You can [put those lines right](#lines-someone-else-said).

**This was not measured on a real pendant's recordings.** They are private, and were not used. Expect worse than the table in a car, a street or a loud room, and for somebody far from the pendant. Languages other than English were not tried either.

It takes 6 to 9 minutes for an hour of recording on a busy Mac, after the words. Labels wait until every recording has its words.

The server listens to 5 minutes at a time and keeps what it heard. When a recording grows, or the server restarts, it goes on from the last finished part, and then compares the voices of all parts. In the same meetings that was as good as listening to half an hour at a time.

### Several hours with a TV

Noise and distance make everybody sound more alike to the server. The more voices a recording has, the more often two people then pass for one.

This was measured on two evenings of 4 and 4.6 hours, put together from public recordings: AMI meetings of four people (ES2014 and IS1009) through the microphone on one person's chest, and between them [VoxConverse](https://huggingface.co/datasets/diarizers-community/voxconverse), speech from videos, as a TV across the room, with comments over it. Then everything was muffled and got steady noise. The server knew people's voices from another meeting, where one person of evening 2 said too little to be known.

| Who has a name | Their own speech that carries it | Speech of others that carries it too |
| --- | --- | --- |
| The one who wears the microphone, evening 1 | 90% of 25 minutes | 1 minute |
| Second person | 89% of 15 | 19 minutes, 1 of them the TV |
| Third person | 93% of 10 | 24 minutes, 1 of them the TV |
| Fourth person | 71% of 12 | 32 minutes, 10 of them the TV |
| The one who wears the microphone, evening 2 | 93% of 18 | 2 minutes |
| Second person | 84% of 16 | 1 minute |
| Third person | 84% of 13 | 3 minutes |

Without the noise, none of these names was on more than a minute of others.

- **Who is close to the pendant is told apart best.** Wear it where it hears you well, and not under thick clothes.
- **Louder noise is worse.** With noise almost as loud as the wearer's own voice, one voice still held nearly 100 people of a TV in 5 hours. The wearer kept their own label, and people further away were not recognized at all or got lines of the TV.
- **One person comes out as two more often** than in a short meeting: evening 1 had 46 people and got 26 speakers with the noise, and 72 without it.

### With dots.scribe-mini

[This engine](transcription.md#conversations) writes who says each line, so the server does not look for the turns itself. It cuts a line only where you said who spoke, and that was about a part of what is one line now. What the engine cannot do is recognize somebody: it hears 5 minutes at a time, up to 6 at the end of a recording, and numbers its speakers from the start in each. So the server still listens to what each voice sounds like, and joins the ones that sound alike across the parts, with the people you named. Everything below holds for these lines too, with one limit when people talk at once.

Now and then the engine does not get through some of the sound, and [Cohere Nano hears that](transcription.md#dotsscribe-mini), which tells nobody apart. Then the server listens to each of those sentences by itself and gives it to the speaker it sounds like, or to nobody. A short sentence says little about a voice, so expect more mistakes there.

Two people's lines can be at the same time. A voice is learned from the moments when nobody else talks, and only if there are fewer than 1.5 seconds of those, from the others too. A name you give to a line counts for the time at which that line is the shortest one, so a "yeah" in the middle of someone's long sentence has a name of its own. So does each of two lines at the very same time.

There is one limit to that. When the recording is transcribed again, a line can begin and end a little earlier or later, and then a name goes to the line that has most of its time. If two people talk over each other for nearly all of two lines of about the same length and you named both, some of their words can get the other's name. So they can when two lines become one, or one becomes two, while somebody else talks.

On 12 pairs of stretches from the same public dinners and meetings, each pair heard as two parts of one recording, 63% of the speech got the right speaker in both parts. With the turns the server finds itself it was 52%. Many of those people talk at once, so both are far below the meetings above.

## Names and voices

A voice is a list of 256 numbers that says what someone sounds like. It is kept in Postgres, in the person's own row and with the finished parts of each recording they speak in, and nowhere else. Nobody can turn it back into speech, but it can recognize that person in other audio, so treat it as private.

- **Voices without a name** are kept too, because naming one is what makes it a person. Each belongs to one transcript and goes when that does. Those in the finished parts go when their recording does, or when you remove any person.
- **A name** makes the voice a person's. Naming more speakers with the same name teaches the server more about how that person sounds.
- **A wrong name on everything a speaker says** is put right by naming that speaker again, which changes that recording only. In either app, press the name, "Someone else spoke here" and "Everything Emma says in this recording". There the last name you gave stays, even if the voice sounds more like someone else's. If a voice was given to the wrong person before, their voice is now a mix of two. Remove the person and name them again.
- **Removing a person** deletes their name and voice from the database. Their words stay, as "Speaker 1" or whichever number they had. The finished parts of all your recordings go too, so one that is still growing is listened to from its start once more. Backups made before then still hold both until they expire, as `docs/backups.md` describes, but putting one back does not bring them back. The voices without a name in that backup go too, because one of them can be theirs. If a recording is labeled again, or they speak in a new one, they come back as a voice without a name.
- **Deleting a recording** makes the server forget how its speakers sounded in it, once it is erased. It learns a named person's voice again from the recordings that are left. Without any, only the name stays.

If a recording gets more pages after it was labeled, its new part is transcribed and listened to, all of it is labeled again, and the numbers can change. Until then the words from before keep the names they had, and the new ones have none. A name you gave in that recording stays on the voice you gave it to. Other names come back by voice.

`docker compose exec worker wordfob retry-transcripts` also tries again to label transcripts where that failed.

## Lines someone else said

When a name is on a few lines of a TV or of another person, press it where it is wrong, and then "Someone else spoke here". "Only these lines" means what you see until the next name, and you can uncheck those that are right. Then choose who said them, or "Leave without a name". Under "Unknown speaker" you can give such lines a name again.

- **Only those lines change.** The name stays on everything else that speaker says, and the server learns nothing about anyone's voice from them.
- **It stays.** What you said of a line goes over what the server hears, also when the recording grows, is labeled again or is transcribed again. If you remove a person, the lines you gave them have no name.
- **What is made from the lines follows.** The summary and your [action items](summaries.md#your-action-items) are written again after about a minute, so what someone else said they would do is no longer yours. Questions and search use the new names at once.

If a name is on most of what it shouldn't be, give the whole speaker another name, or [have the recording labeled again](#label-older-recordings-again).

## Label older recordings again

A recording keeps the labels it got, also when an update tells voices apart better. To have some labeled again, and their titles, summaries and [action items](summaries.md#your-action-items) written from the new labels, open each in the web app and copy the id from the end of its address:

```sh
docker compose exec worker wordfob label-again <id> <id>
```

The words, the audio, what you corrected and the people you named stay, and each recording keeps its old labels and summary until the new ones are there. The server still knows what it heard in most of the recording, so it listens to the last few minutes only. It listens to all of it if you removed a person since. Names that came by voice can go from a line or come to one, which is what this is for.

**A name you gave in the recording itself stays on every line that speaker had then.** If that speaker had already taken in other people, their lines keep the name too, until you [say who said them](#lines-someone-else-said).

## Which speaker is you

For [questions](summaries.md#questions) such as "What did I say yesterday?", name your voice as you would anyone else's. Then press your name at something you said, in either app, and check "This is me".

It also gives you [action items](summaries.md#your-action-items), which there are none of before, and keeps recordings you never speak in out of [your day's recap](summaries.md#your-day-and-a-tv). For recordings that already have a summary, have it written again as described there.

The choice applies to all your devices. Check it for another person to switch, or uncheck it to clear it. Renaming the person keeps the choice. Removing them clears it. No speaker labels change.

Through the API, find your `id` in `GET /v1/people` and send `PUT /v1/people/self` with `{"person_id": "<your id>"}`. The server answers `204` and shows that id as `self_id` in `GET /v1/people`. Send `{"person_id": null}` to clear it.

## Why these models

[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) runs both:

- [pyannote segmentation 3.0](https://huggingface.co/csukuangfj/sherpa-onnx-pyannote-segmentation-3-0) (MIT, 6 MB) hears when somebody speaks and when the speaker changes.
- [WeSpeaker ResNet34-LM](https://huggingface.co/csukuangfj/speaker-embedding-models), trained on VoxCeleb ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), 27 MB), tells voices apart.

Both download without an account or terms to accept. They are fixed to one version, because voices from different models cannot be compared.

NVIDIA's TitaNet was the first choice and did worse. TitaNet small found different people 0.73 to 0.83 alike across the meetings, and heard everyone in one of them as a single person. Both sizes stopped with an error on more than about two minutes of speech. With WeSpeaker, one person's recordings were mostly 0.62 to 0.93 alike and two people's at most 0.39, so the server counts voices as one person's from 0.5. Where several voices are already one speaker, what counts is how alike they are on average, not how alike their average voice is. In an average voice the differences between people fade and the noise they share stays, so it sounds like anyone.

On its own, sherpa-onnx split four people into 9 to 26 speakers. A second pass in `server/src/wordfob/recordings/speakers.py` joins the ones that sound alike.
