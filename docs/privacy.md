# What is recorded, where it is kept and who gets it

Wordfob is an app on your iPhone, and a server that you run yourself if you want one. The people who make it run neither, and get none of your recordings or words. The app sends them nothing about how you use it.

This page is Wordfob's privacy policy and says what the software does. It is not legal advice.

- [What is recorded](#what-is-recorded)
- [On your iPhone](#on-your-iphone)
- [On your server](#on-your-server)
- [Who else can get your words or audio](#who-else-can-get-your-words-or-audio)
- [Deleting](#deleting)
- [Recording other people](#recording-other-people)

## What is recorded

The pendant records the speech around whoever wears it. That includes other people, on the phone or in the room, whether or not they know about it. It goes on until you turn recording off with the pendant's own button.

With each piece of audio the pendant keeps when it was recorded. The app reads no location, from the pendant or from the iPhone.

## On your iPhone

The app copies the audio from the pendant over Bluetooth. Once a copy is on the iPhone and has been checked, it is cleared from the pendant, so **without a server your iPhone has the only copy**.

| What | Where |
| --- | --- |
| The audio exactly as the pendant recorded it, with its times and the pendant's number | In the app's own storage. It is part of the iPhone's backups, so iCloud has it if you use iCloud Backup. |
| When each sync ran and what it copied | The same |
| Which parts of the audio did not arrive, when and over which connection to the pendant, and which of them may have come late | The same |
| A list of what you deleted: the pendant's number, which pages and when, without words or audio | The same |
| To read without the server: transcripts you opened, with their summaries, chapters and action items, what was heard before you corrected it and corrections that no longer fit. The title of every recording and who spoke in it, by the names you gave them, or that it has no words, and the recap of every day. | In the app's own storage, but not in the iPhone's backups. They go when you disconnect from the server. |
| Whether the lock is on, which alerts, shortcuts and widget you turned on or off, and what the alerts go by: the last sync, since when something was wrong, and when each is due | In the app's own storage, and in the iPhone's backups |
| The pendant's battery, the time of the last sync and whether everything is backed up, for the widget | In a file that only the app and its widget can read, and in the iPhone's backups. It holds nothing else, and none of this while the lock is on or the widget is off. |
| The server's address and name, this iPhone's token for it, and the company you allowed to get your questions | In the iPhone's Keychain, on this iPhone only |

If you [move your recordings to another app](setup.md#move-your-recordings-from-pendant-to-wordfob), the folder on your Mac holds a copy that isn't encrypted, until you delete it.

Sample recordings are made up and come with the app. They stay on the iPhone, apart from yours, and are deleted when you leave them. They are sent to nobody.

With the lock on, in the app's Settings, the app shows nothing until you unlock it with Face ID, Touch ID or your passcode. An alert then says only that something needs you, the widget says only that the app is locked, and Siri doesn't say how a sync went. iOS checks your face, and the app learns only yes or no. The lock hides what the app shows. It doesn't encrypt the recordings, which are as private as the iPhone's own passcode makes them. A recording that plays goes on when you leave the app.

Alerts are made on the iPhone and go through no server. They never say what was recorded. What you ask Siri goes to Apple by [Apple's own rules](https://www.apple.com/legal/privacy/data/en/ask-siri-dictation/).

The app sends recordings to nothing but a server you connect it to. Connecting tells that server the iPhone's name, that it is an iPhone and the app's version.

## On your server

A server you connect gets every recording, always over https. It turns them into text, and works out how many people speak and who is who. It does all of that on its own computer. It keeps:

- the audio as the pendant recorded it, and a playable copy
- transcripts with the time of every word
- with [dots.scribe-mini](speakers.md#with-dotsscribe-mini), which of the voices it heard says each line: a number such as 0 or 1, and the same voice has another one every few minutes. It says nothing about how anyone sounds, and it stays when the line gets another name
- what you corrected in transcripts and titles, beside the words it had heard or written, also when a correction no longer fits
- numbers that stand for the meaning of each line, for search
- speakers' [voices, as 256 numbers each](speakers.md#names-and-voices), the names you give them, which one is you, and which lines you said were someone else's
- titles, summaries, chapters, action items and recaps, if you chose [a language model](summaries.md)
- the words you taught it to know
- a list of what you deleted, without its words or audio. With it, the server refuses a recording you deleted even if a phone sends it again, and a backup that you [put back on this server](backups.md#recordings-you-deleted) doesn't return it. [A new computer](backups.md#move-to-another-computer) knows only the deletions in the backup you give it, until an iPhone that knows of more connects to it.
- the name, kind and last use of each phone, browser and [tool](mcp.md) that may connect, and a hash of its token
- a daily [backup](backups.md) of the database, the newest 7 unless you change that
- once you put a backup back, the ID of each phone, browser and tool you took access from, and when, in a file beside the backups
- the [recovery key](backups.md#lock-backups-with-a-recovery-key) that locks those backups, if you made one

It does not keep what you search for, your questions or the answers.

If you [try a new version on your own days](recaps.md#your-own-days) before you update, that copies the words of all your recordings, not their audio, into a database in the computer's memory, which is gone when the check ends, or within 12 hours if something killed the check. For the days it tried, the transcripts and what was written about them stay in a folder on that computer until the next try or until you delete it. Only a model on your own computers gets those words.

A browser you sign in with keeps three things until you sign out: its sign-in, which company you allowed to get your questions, and that its list shows recordings without words, if you turned that on.

**The server does not encrypt what it keeps, except its backups once you make a [recovery key](backups.md#lock-backups-with-a-recovery-key).** Everything else, and a backup made before that, is as private as [the disk it is on](encryption.md).

## Who else can get your words or audio

Nobody, until you choose one of these. The app's Settings, under Who gets your words, shows the first two as your server has them now.

| Who | What they get | When |
| --- | --- | --- |
| The company that runs a [hosted language model](summaries.md#a-hosted-model-with-your-own-key) | The words of every transcript as you corrected them, also of recordings from before you chose it, with a number for each speaker and which one is you. For a summary, not those of a recording with only a word or two. For a day's recap, the titles, also those you wrote yourself, with the summaries. Your questions, with the lines that may answer them, their day and time and the names you gave their speakers. Never audio. | Once the server's settings name it. Transcripts and titles then go by themselves. The iPhone app and the web app send a question only after you said yes to that company there, and ask again when the server names another. A program of your own that uses [the server's API](api/README.md) sends one when it asks, and nothing asks you about the company first. |
| A [tool such as Claude](mcp.md), and the company that runs its model | The transcripts, when the words were said, speakers' names, titles and summaries it asks for, as you corrected them. Never audio or voices. | While it has a token you made for it |
| Whoever runs a [bucket](scaling.md#keep-audio-in-an-s3-compatible-bucket) for the playable audio | That audio, not encrypted by the server | Once the server's settings name it |
| Whoever you [share or export](export.md) a recording to | The audio and its transcript with the names of its speakers, not encrypted. The `.json` files of an export from your server also have what was heard before you corrected it, and corrections that no longer fit. | When you share it |
| Apple | An action item you add to Reminders, in the words you leave there, with when it was said and a link that holds the pendant's number and the place in the recording. Never audio. | When you add it, if your Reminders sync with iCloud. The app says so before the first one. |
| Apple | What is in your iCloud backup | Your iPhone's settings decide |
| Apple, which passes it on to the people who make Wordfob | Crash reports, and statistics on how the app is used. With TestFlight, also the feedback you send. Never recordings or their words, unless you write them into the feedback. | With the App Store, only while [Share With App Developers](https://support.apple.com/en-us/108971) is on in your iPhone's settings. With TestFlight, always. |

With a [language model on your own computers](summaries.md#a-model-on-your-own-computer), the words stay there.

The server downloads its speech and speaker models from Hugging Face the first time it needs them. That shows Hugging Face the server's internet address and which model it wants, and nothing you recorded.

## Deleting

- **From the iPhone:** deleting the app deletes its recordings, and those that aren't on a server are then gone. iCloud and other backups of the iPhone keep theirs until they expire. The connection to your server stays in the Keychain, so disconnect in Settings first.
- **From the server:** `docker compose down --volumes` [deletes everything it keeps](setup.md#stop-or-remove-it), except what is in a bucket or a backup folder you chose.
- **One person:** removing a speaker's name deletes their voice too. Their words stay.
- **One recording, or several:** delete them in the iPhone app, or with [the server's API](api/README.md). They are hidden at once, on every iPhone of yours that reaches the server. For 30 days you can put them back, under **Recently deleted** in the app's Settings. Then they are erased, or sooner if you choose **Delete now**:
  - **From the pendant** as always, once a checked copy is on the iPhone.
  - **From the iPhone** with their transcripts, as soon as the pendant has shown that it no longer has them. If the pendant doesn't come back, the iPhone waits 30 more days for it. The app has to run for this, and does so whenever you open it or the pendant connects.
  - **From your server** with everything made from them. If it is away, the app says so and tells it later. [Its backups](backups.md#recordings-you-deleted) hold them until newer ones replace them.
  - **Not from backups of the iPhone**, such as in iCloud, which keep theirs until they expire. If you restore one, your server's list removes the recordings again. Without a server they are back.
  - **Not from what you shared, exported or added to Reminders,** nor from the folder of [a version you tried](recaps.md#your-own-days). Delete that yourself.
- **What a company or a tool already got** is no longer in your hands. Its own rules say what it does with it.

## Recording other people

You decide when the pendant records, so asking the people around you is up to you. The app doesn't tell them.

- In many places you need the agreement of everyone in a conversation to record it. Which rules apply can depend on where you are and where they are. Look up the law for both.
- Say that you are recording before you start, and what happens with it: that it is turned into text, and whether a company gets the words.
- If someone says no, turn recording off with the pendant's button.
- Workplaces, schools, courts and clinics often have rules of their own.
