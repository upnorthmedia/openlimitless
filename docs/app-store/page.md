# The words on the App Store page

They follow the voice in [DESIGN.md](../../DESIGN.md#voice): plain facts, said to one person. Each block goes into the field of the same name in App Store Connect, in English (U.S.). The limits are [Apple's](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information).

| Field | Limit | Value |
| --- | --- | --- |
| Name | 30 characters | Wordfob |
| Subtitle | 30 characters | Recordings from your pendant |
| Primary category | | Productivity |
| Secondary category | | Utilities |
| Support URL | | https://github.com/upnorthmedia/wordfob/blob/main/docs/support.md |
| Marketing URL | | https://github.com/upnorthmedia/wordfob |
| Privacy Policy URL | | https://github.com/upnorthmedia/wordfob/blob/main/docs/privacy.md |
| Version | | 1.0 |
| Copyright | | the year and the account's seller name |
| Price | | Free |

The name and the subtitle name no other product, because Apple refuses that in both. The description names the Limitless Pendant once as what the app works with, since nobody could tell otherwise whether it's for them, and says that the project is independent.

## Promotional text

170 characters at most. It can change without a new version.

```text
No pendant at hand? Open the sample recordings on the first screen to try transcripts, search and the recap of a day.
```

## Description

4,000 characters at most.

```text
Wordfob copies the recordings off your Limitless Pendant and keeps them on your iPhone, where you can play and share them. It needs no account.

You need a Limitless Pendant, a small voice recorder that you wear. To look around without one, open the sample recordings on the first screen.

With the iPhone alone

• Recordings come over by Bluetooth, also while the app is in the background.
• Once a recording is proven to be saved on your iPhone, its space on the pendant is cleared, so the pendant can go on recording.
• Delete a recording, and put it back within 30 days if you change your mind.
• Get an alert when the pendant is nearly full or nothing was synced for a day.
• Lock the app with Face ID, see the pendant's battery in a widget, and ask Siri to sync.

With a server you run yourself

The server is free, open source and optional. It runs on a Mac or Linux computer of yours that stays on, and setting it up takes some experience with a command line. Then you can also:

• Back up every recording. The app says "Backed up" only when your server has confirmed every byte.
• Read what was said, and tap a word to hear it. Transcripts have mistakes, and you can correct them.
• Search by words or by meaning.
• See who said what, once you've named the people you talk to.
• Get titles, summaries, to-dos and a recap of each day, and ask questions about your recordings. This needs a language model that you choose for your server.

Where your recordings go

They stay on your iPhone, in its backups and on your own server. The people who make Wordfob get none of them, and there are no ads and no tracking. If you set your server to use a company's language model, that company gets the words, never the audio. The app names the company and asks before it sends your first question there.

Your pendant records other people too

In many places, everyone in a conversation has to agree before you record it. Asking them is up to you. The app reminds you of that before you connect a pendant.

Wordfob is an independent project. It isn't affiliated with or endorsed by Limitless or Meta. It has been tried with one pendant, with firmware 1.1.20.
```

## Keywords

100 bytes at most, with commas and no spaces. No name of another app or company goes in here, and neither does Wordfob, because Apple searches the app's name anyway.

```text
pendant,wearable,recorder,voice,transcript,conversation,speech,memory,notes,bluetooth,audio,backup
```

## Screenshots

[The pictures](screenshots) are the app's own screens over its sample recordings, on an iPhone 17 Pro, with a few words above each. Nothing real is in them. The order is the order on the page:

1. [Your pendant’s day, in short](screenshots/1-recap.png): the recap and the to-dos
2. [Tap any word to hear it again](screenshots/2-transcript.png): a transcript while it plays
3. [Ask your recordings a question](screenshots/3-answer.png): an answer and where it comes from
4. [Find the moment you need](screenshots/4-search.png): search
5. [Recordings come over from your pendant](screenshots/5-pendant.png): the pendant in Settings

The words under each title say what the feature needs, such as your own server. Three screens run off the bottom edge. Nothing in a screen is changed.
