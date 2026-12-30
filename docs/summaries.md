# Titles, summaries, a daily recap and answers

A language model you choose can read each transcript once it is ready and write a title and a short summary. Once it knows [which voice is yours](#your-action-items), it also lists action items: what you still have to do. Each links to the second it was said. A recording of 15 minutes or more also gets up to 12 chapters, each with the time it starts. Once a day's recordings have summaries, it writes a recap of the day. It also answers questions about what was said.

The iPhone app and the web app show a recording's title in the list, its summary, chapters and action items on its page, and each day's recap under the day. The iPhone app calls action items To do. In both you can [correct](transcription.md#correct-what-was-heard) a title, and yours stays when the summary is written again.

A recording that is still growing keeps its title and summary until new ones replace them. They are written again every 15 minutes at most, and once more after it ends: at once when the pendant has begun another recording, and otherwise within those 15 minutes.

In the iPhone app, Add to Reminders under an action item offers it to Apple's Reminders. You can change the words there before you add them. The reminder has a link that opens the recording at the second it was said. If your Reminders sync with iCloud, its words go to Apple.

This is off until you choose a model. **A local model keeps the words of your transcripts on your own computers. A hosted model is sent them.** Audio is never sent to either kind.

A TV or a video that plays near you is [left out](#your-day-and-a-tv), as far as the model can tell.

A model can be wrong. Use the link on an action item or an answer to hear what was said.

## A model on your own computer

The server talks to any program that answers like OpenAI's Chat Completions. With [Ollama](https://ollama.com) on the computer the server runs on:

1. Get a model, such as `ollama pull gemma4`. Larger ones write better and need more memory.
2. Put these lines in `.env`:

    ```sh
    WORDFOB_AI_PROVIDER=local
    WORDFOB_AI_MODEL=gemma4
    ```

3. Start the server again, so that it reads them: `docker compose up --detach --wait`

It looks for Ollama at `http://host.docker.internal:11434/v1`. That name is the computer Docker runs on. For another program or another computer of yours, set `WORDFOB_AI_URL`. LM Studio, for example, is at `http://host.docker.internal:1234/v1`.

With `local`, the server connects only to addresses that are private: this computer, your home network or your VPN. If the name leads anywhere else, it sends nothing and says so. It also refuses Ollama's cloud models, which have `cloud` in their name and run on Ollama's servers. To be sure of Ollama itself, [turn its cloud features off](https://docs.ollama.com/faq#how-do-i-disable-ollama-cloud-features).

**On Linux**, which has not been tried yet, Ollama listens where containers cannot reach it. Set `OLLAMA_HOST` to the address `ip -4 addr show docker0` prints, such as `172.17.0.1`, in [Ollama's service](https://docs.ollama.com/faq#setting-environment-variables-on-linux). A firewall on that computer has to let Docker's networks reach port 11434. Don't use `0.0.0.0`, which opens Ollama to your whole network.

**Context length.** Ollama reads 4,096 tokens at once on a computer with less than 24 GB of graphics memory, and drops what does not fit without saying so. The server therefore sends a long transcript in parts that fit in 4,096. If you [give Ollama more](https://docs.ollama.com/context-length), say so here too, and it reads more at once and writes better summaries of long recordings:

```sh
WORDFOB_AI_CONTEXT_TOKENS=32768
```

**Reply length.** Each local reply has a 600-token limit, so a model that keeps writing blank lines does not hold up other recordings. So that a long answer still fits, the server also tells the model how long each title, summary and chapter may be, and asks about 12 voices at a time when it [tells a TV from people](#your-day-and-a-tv). If the model reaches the limit, the server asks once more for a short reply. Both attempts share a two-minute wait budget, or less if someone is waiting for an answer. If a summary or recap still cannot be written, the worker moves on and retries the job later.

## A hosted model, with your own key

```sh
WORDFOB_AI_PROVIDER=hosted
WORDFOB_AI_URL=https://api.openai.com/v1
WORDFOB_AI_MODEL=<the model's name>
WORDFOB_AI_KEY=<your key>
```

Then start the server again. The service has to offer Chat Completions with structured outputs, as OpenAI and [OpenRouter](https://openrouter.ai) (`https://openrouter.ai/api/v1`) do. The key stays in `.env` and is sent to that address only. It is never saved in the database, shown in the app or written to the log.

The company that runs the model gets the words of every transcript, including those of recordings you made before you chose it, and its own rules say what it does with them. For a day's recap it gets the title and summary of each recording, also a title you wrote yourself. When you ask something, it gets the question too, with the lines that may answer it and the names you gave their speakers. Before each summary it gets the same words once or twice more, to [tell a TV from people](#your-day-and-a-tv), with a number for each voice and which one is yours, but no names. If you speak in it, it gets your lines and what was said around them again to find your action items, and the lines around each possible one up to three times. It bills you for each request. The server assumes the model reads 64,000 tokens at once. `WORDFOB_AI_CONTEXT_TOKENS` changes that.

## Your action items

**There are none until you [say which voice is yours](speakers.md#which-speaker-is-you).** Without that the server cannot tell your plans from what a TV or somebody else said, and a list with those in it is no use. Titles, summaries, chapters and recaps do not wait for it.

After that, the model gets your own lines and what was said within 20 seconds of them. It lists what you said you will do, or were asked to do, if it is clear what that is. Wishes, ideas, advice, things done right there and what somebody else will do are left out. So is what sounds like a show, even if the server took an actor's voice for yours, which can happen in a recording of several hours. Whatever is in doubt is left out too, so expect it to miss one now and then.

On 40 short made-up conversations, `gemma4:e4b-it-qat` listed 24 of the 30 tasks in them, and 2 that were none, such as putting on shoes before leaving. A real day has more jokes, half sentences and shows in it, so expect more wrong ones there. Those were written in English. In other languages it may list more that nobody can use later, such as "Talk to him".

**If something on the list is what somebody else said,** your name is on their line. [Take it off that line](speakers.md#lines-someone-else-said), and the list is written again without it.

## Your day, and a TV

A pendant also hears the TV. Before the server has a summary written, it asks the model which [voices](speakers.md) are people who are there and which come from a TV, a video, a radio or a podcast. What those say stays in the transcript, and is left out of the title, the summary, the action items, the chapters and the recap.

**Say which voice is yours.** [Name it and check "This is me"](speakers.md#which-speaker-is-you). It tells the model who you are, and the server who only listened:

| Recording | Title and summary | Action items and the day's recap |
| --- | --- | --- |
| You speak in it | About what people said there | Yes |
| You never speak in it, such as a meeting you listen to | Yes | No |
| Only a TV or a video, and the model notices | Yes, and the title starts with "TV or video:" | No |

Until you say which voice is yours, a recording without you counts for the recap like any other. If the server could not tell any voices apart in a recording, it counts too.

What to expect was measured on 39 short made-up recordings, with `gemma4:e4b-it-qat` and the owner's voice known. Real recordings are harder, because the server also mixes up voices.

- **Real conversations:** none of the 15 lost a line, a meeting and a lesson the owner only heard among them.
- **People and a TV together:** 9 of 11 were sorted without a mistake, and the other two had one line on the wrong side.
- **Only a TV, a video or a podcast:** all 13 stayed out of the day. The model itself noticed 7, those with a host, a commentator, news or advertisements. Acted scenes pass for people and get an ordinary title. They stay out because the owner is not heard in them.

So an acted show can still get into the summary of a recording you speak in at another time.

Summaries that are already written stay as they are. To have them written again, after you said which voice is yours or chose another model:

```sh
docker compose exec worker wordfob summarize-again --since 2026-12-24
docker compose exec worker wordfob summarize-again --all
```

Each keeps what it has until the new one is ready, and a title you wrote yourself stays. A hosted model bills for all of them again.

## The day

A recap covers the recordings that started on one day and are [part of yours](#your-day-and-a-tv), in the time zone in `.env`. `server/scripts/setup` writes this computer's:

```sh
WORDFOB_TIME_ZONE=America/Chicago
```

Without it, days are in UTC. A recap is written again when another recording of that day gets a summary.

## Questions

Type a question such as "What did the mechanic say about my car?" into the search, then press Ask it as a question on the iPhone, or Ask above the results in the browser. Pressing a moment in the answer plays it. For other programs there is `POST /v1/ask`, which `docs/api/openapi.yaml` describes.

With a hosted model, the iPhone app and the web app first name the company and ask whether it may have your questions, and they ask again when you set another one. Each iPhone and each browser asks for itself. You can take a yes back: on the iPhone in Settings, under Who gets your words, and in the browser with Stop sending, above the search results. Signing out of the browser takes it back too.

- The server can read simple questions like "What did I say yesterday?" itself. For other wording it asks the model whose words to look for and on which days. It gives the model today's date and only names in the question. It keeps to a day only if the question names one as the time something was said or happened: "Who called me?" and "What is the plan for Monday?" look at every day. A model can still mistake a speaker or a date.
- The server finds the lines that may answer it, the same way search does, by meaning and by words. The model sees those lines, with the day and time of each recording and the names you gave the speakers, and nothing else.
- The model has to quote the words behind each sentence of its answer. The server looks those words up in the transcript to link to their second, and leaves out a sentence whose words nobody said.
- When nothing was said about it, there is no answer. The server does not keep questions or answers.

**Who and when.** "What did Sam say yesterday?" is answered from the lines Sam said on that day, and links to no others. If there are more than the model can read at once, it gets those that fit the question best.

- Sam has to be a speaker you [gave a name](speakers.md#names-and-voices). A line that was given to the wrong speaker is missed, or answered from by mistake.
- Without a speaker of that name, the answer comes from what anyone said.
- [Mark which speaker is you](speakers.md#which-speaker-is-you) and "What did I say yesterday?" sends the model only your lines from that day. The model is told they are yours, without your name as a label. If you have no lines that day, there is no answer.
- Without a mark the server looks at everyone's lines that day, and says so in `notice` even if it finds no answer. "What did Sam tell me?" still asks for Sam's words, not yours.
- Days are in the time zone in `.env`, as for [the day](#the-day). What was said after midnight belongs to the next day, and a recording without a time to none.

An answer takes a few seconds with a fast model and can take minutes with a slow one. With `WORDFOB_AI_CONTEXT_TOKENS` higher, the model sees more lines.

## When something goes wrong

- **The model is off or busy.** Transcripts and search keep working. The server tries again for a few minutes, and then every hour until the model is back.
- **You asked something meanwhile.** The answer says that the model is off or busy, or why it gave none. Ask again once that is settled.
- **The model refuses, or its answer cannot be used.** After 5 tries the summary says why. Mend the settings and start the server again, which tries every failed one again.
- **You chose another model.** Summaries that are already written stay as they are, until you [have them written again](#your-day-and-a-tv).
- **A long recording has no chapters.** If its summary is from before there were chapters, the server adds them after an update, newest first, once nothing else is waiting. The model reads the transcript again for that, and a hosted one bills for it. The title, the summary and the action items stay as they are. There are also none when the talk stays with one thing.

To stop, remove the line with `WORDFOB_AI_PROVIDER` from `.env`, and the one with `OPENLIMITLESS_AI_PROVIDER` if there is one from before the server was called Wordfob. Then run `docker compose up --detach --wait`. What was written stays. If you correct a recording's words meanwhile, its summary is written again once you choose a model.
