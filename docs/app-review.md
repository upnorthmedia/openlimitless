# Notes for Apple's app review

The app needs a pendant, and its transcripts need a server somebody runs. A reviewer has neither, so the app brings sample recordings. [Apple's guideline 2.1](https://developer.apple.com/app-store/review/guidelines/#app-completeness) accepts a demo mode in place of an account once Apple has agreed to it, so the notes ask for that first.

Paste this into Notes under App Review Information in App Store Connect, and leave Sign-in required off:

```text
Wordfob has no accounts and nothing to sign in to. It works with a Limitless Pendant, a wearable voice recorder that connects over Bluetooth, and optionally with a server the user runs at home. As you will have neither, we ask you to accept the built-in sample recordings as its demo mode. They run the same screens and the same code as a real pendant does.

To open them:
1. Open the app. On the first screen, tap "Try sample recordings". The same button is at the bottom of the Settings tab.
2. A simulated pendant connects and copies four recordings in a few seconds. The list shows three of them, because nobody speaks in the fourth.

What to try:
- Recordings: tap one to open it, then "Transcript" and the play button at the bottom. The transcript follows along. Tap any word to hear it from there.
- Recordings without words: turn on "Show recordings without words" under the first day. The fourth recording appears at the end of yesterday's.
- Speakers: a name such as "Speaker 1" stands beside each turn in the transcript. Tap it to say who that is, and the list of recordings names them too. Tap the name again to change or remove it, or to mark that person as yourself.
- Corrections: in an open recording, tap the three dots and "Correct words". Tap a word, write another one and save. "Undo" under the line brings the old words back, and tapping the title changes that. "Done" at the top ends it.
- Summaries: each recording with words has a title in the list, and its page opens with a summary and what is left to do. Under "Yesterday", tap "Recap and 3 to-dos", then "2 more" beside the first to-do, and tap one to hear it.
- Search: type "plumber" or "dentist", then tap a result. The recording opens at that moment. Type "bread Emma" to see a partial match, which names the word nobody said.
- Ask: in Search, type "When can I pick up the car?" and tap "Ask it as a question". Tap the quote under the answer to hear it. The samples' answers, titles, summaries and recap are written in advance. For real recordings, a language model that the user chose for their server writes them.
- Share: tap the share button in an open recording, or "Select" beside the first day to pick several. The files are the sound and the transcript.
- Delete: tap the trash can in an open recording, or "Select" to pick several. The app says what is erased and when before it deletes. In Settings, "Recently deleted" puts a sample back, or erases it with "Delete now". The user's own recordings and server are not touched.
- Settings: the pendant's connection, battery and storage, "Sync now" and "Sync history". Under Privacy, "Who gets your words" says "Only your server" for the samples. The privacy policy opens in the browser.

Three things are left out of the samples, because they need a real recording or a server: "Add to Reminders" under a to-do, "Transcribe again" in the menu of an open recording, and "Word list" in Settings. Chapters appear in the summary of recordings of about 15 minutes and longer, and the samples are shorter.

Four things belong to the app itself, so they are in its own Settings, under "This iPhone", once you tap "Leave samples". "Lock with Face ID" covers the app, and the samples too, until the iPhone's owner unlocks it. "Alerts" tells you about a full pendant, a day without a sync or a backup that stopped, and asks for notifications only when you turn one on. "Siri and shortcuts" is for the actions "Sync now", "Search recordings" and "Play the latest" in the Shortcuts app. "Widget" shows the pendant's battery, the last sync and the backup on the Home Screen.

Apart from those web pages, the samples need no network, no Bluetooth and no permission. All voices are computer-generated. A line at the top of every screen says these are samples. "Leave samples" deletes them and returns to the app as it was.

With a real pendant, "Connect pendant" first shows a page on what is recorded, that it records other people too and that asking them is up to the wearer. After "Agree and connect", iPhone's own sheet for adding a Bluetooth accessory opens. If the user's server uses a company's language model, the app names that company and asks before it sends the first question. The camera is used only to scan the pairing code that the user's own server shows.
```

Before each submission, open the samples on a Release build and follow these steps. When the app gets a new feature, the samples have to show it, and this text has to name it.
