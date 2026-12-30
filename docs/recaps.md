# How good the recaps are

`server/scripts/recaps` writes titles, summaries, action items and recaps with the code in your checkout and the model on your own computer, and finds what is wrong with them. It does that in two ways:

- **On made-up recordings.** It knows what is true about each of them, and fails when the new version makes more mistakes than the last one did.
- **On your own days**, with `--live`. It takes a private copy of your server's words, writes about the newest days again and puts that beside what your server shows now. You read which is better.

Run both **with every change to what titles, summaries, action items or recaps are made from**: the model, what it is asked, which voices or lines count as your day, how lines are joined or left out, and how a transcript names its speakers. Do it before the new version goes on your server. Made-up recordings alone have missed faults that a real day showed at once.

It runs on your own computer and never in GitHub Actions.

## Made-up recordings

```sh
WORDFOB_AI_MODEL=<your model> server/scripts/recaps
```

It needs [uv](https://docs.astral.sh/uv/), Docker and a [model on your own computer](summaries.md#a-model-on-your-own-computer). The model's name, address and context come from the same settings as the server's, taken from the environment and not from `.env`. A hosted model is refused, so nothing is sent to a company. On a Mac Studio with Gemma 4 12B it takes about 25 minutes.

`server/recaps/made_up.toml` holds 78 recordings that nobody ever made: calls, meetings, clips on a phone, a show on TV with people talking over it, a podcast that was already on, a single word. With each one stands what has to be told, what must not be, which action items are real, and whether it belongs to your day. Four days made of them get a recap. The recordings in the group `held-back` are for confirming a change. Do not look at them while you work on one, or they stop being a test.

**It ends with an error** when, compared with the baseline of the same model:

- a recording or a day has a new serious mistake every time: it was not written, tells what it must not, or is on the wrong side of your day, or
- either group has more than 0.15 more mistakes for each recording.

The other kinds are something important left out, an action item that is missing, wrong or listed twice, and a line or speaker named by its number. The model draws lots, so a change of wording moves a few of them either way. That is what the second bar is for. The draws are the same in every run, so the same code gives nearly the same answers.

| To | Run |
| --- | --- |
| Try a change while you work on it | `server/scripts/recaps --only tuning`, or the names of a few recordings |
| See what is chance | `--rounds 3` writes everything three times, with other draws |
| Read what was written | the file it names at the end, `made-up.md` |
| Keep a run as the baseline | `--rounds 3 --save-baseline` |

Save a baseline only for a change you have read the words of and want to keep, or for another model, and commit it with that change. Add a recording when a real one shows a fault that none of these has. **Make it up from nothing.** A real line, name or fact never goes in, not even reworded.

## Your own days

Run it on the computer your server runs on, before you update the server:

```sh
server/scripts/recaps --live
```

It takes the newest 7 days, or those you name with `--day 2026-12-24 2026-12-26`. The model and the time zone are your server's, unless you set others. Seven days, some with recordings of over 5 hours, took an hour and a half on a Mac Studio with Gemma 4 12B.

1. It reads the words from your server's database into a new one that is in memory and gone at the end. If something kills the check, that copy lasts up to 12 hours: `docker rm -f` removes the container whose name begins with `wordfob-recaps-`. No sound is copied. Your server keeps running, and nothing on it changes.
2. It brings that copy to your checkout's version and has everything written about again.
3. It puts each day in a folder, in `~/.local/share/wordfob/recaps/live` or where `WORDFOB_RECAPS_DIR` says. `README.md` in it has the live recap and the new one, then the same for each recording, with its transcript beside them.

**Read them against the transcripts.** Counting is not enough: a recap can be well written, complete and about somebody else's life. Ask of each sentence: did this happen to the person who wears the pendant? Was it said by somebody there, or by something that played? Does the action item belong to them?

What prints on the screen is only times and kinds of mistakes. The folder has real words, from you and from people who did not choose to be recorded:

- It must not be in a git checkout, and the script refuses one that is.
- Nothing from it goes into a commit, a pull request or an issue. Describe a fault without its words.
- An assistant that runs on a company's computers sends what it reads there. Let one read the folder only if you are fine with that.
- Each run deletes the folder of the one before. Delete the last one when you are done: `rm -r ~/.local/share/wordfob/recaps/live`.

### Marks

Once you have read a day, write down what is true about it, and the next version is judged by that without reading it all again. Marks are files in the same private folder, `marks/2026-03-01.toml`, one for each day:

```toml
# The recap of the day
tells = ["deposit"]
never = ["cargo ship", "your phone is broken"]

# The recording that began at 18:34
["18:34"]
day = true
tells = ["washer|washing machine"]
never = ["cargo ship"]
to_dos = ["send .*deposit"]
may = ["call .*roofer"]
```

`tells` has to be there, `never` must not. `day` says whether the recording belongs to your day. Every action item in `to_dos` has to be listed, those in `may` can be, and any other is wrong. All are regular expressions, and each begins at the start of a word. Leave out what you do not want judged. With marks, the check fails when the new version makes more mistakes in a recording or a recap than your server did, or a serious one that your server did not. Another false story counts too, even when it takes the place of one your server tells.

**A line under Worse is a place to read, not yet a verdict.** The model draws lots here too: the version a server already ran, tried on that server's own days, was called worse in 5 of 70 recordings and recaps. `--rounds 3` writes the days three times and shows what comes back each time. It works the other way as well. A false story can be gone from the recap and be there again in the next, or be replaced by another that your marks do not know yet.

Deleting a recording on your server does not touch the marks. The check says when a mark has no recording any more, so you can delete it too.
