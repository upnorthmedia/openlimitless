# Notes for Apple's app review

The app needs a pendant, and its transcripts need a server somebody runs. A reviewer has neither, so the app brings sample recordings, and a video shows a real iPhone pairing with a real pendant. [Apple's guideline 2.1](https://developer.apple.com/app-store/review/guidelines/#app-completeness) accepts a demo mode in place of an account once Apple has agreed to it, so the notes ask for that first.

In App Store Connect, under App Review Information, paste this into Notes, attach the video and leave Sign-in required off. TestFlight's Test Information has a field for the same notes. Apple takes 4,000 bytes at most.

```text
Wordfob has no accounts and no sign-in. It copies recordings from a Limitless Pendant, a wearable voice recorder the user already owns, over Bluetooth, and plays them. Optionally it backs them up to a server the user runs at home, which transcribes them. You will have neither, so please accept the built-in sample recordings as the demo mode. They run the app's own screens and code.

VIDEO
The attachment, filmed by a camera, shows a real iPhone pairing with the real pendant and syncing. The sync finishes at about 0:31. To hear a recording play, use the samples.

OPEN THE SAMPLES
On the first screen tap "Try sample recordings" (also at the bottom of Settings). A simulated pendant connects and copies four recordings. Three are listed, as nobody speaks in the fourth. They need no network, Bluetooth or permission. All voices are computer-generated.

TRY
- Recordings: tap one, then "Transcript" and play. Tap a word to hear it.
- "Show recordings without words" under the first day lists the fourth.
- Speakers: tap "Speaker 1" in a transcript to name them. Tap a name, then "Someone else spoke here", to change only some lines.
- Corrections: three dots, "Correct words", tap a word.
- Summaries: under "Yesterday" tap "Recap and 3 to-dos", then a to-do to hear it.
- Search: type "plumber" and tap a result.
- Ask: in Search type "When can I pick up the car?" and tap "Ask it as a question". The samples' answers and summaries are written in advance. For real recordings, a language model the user chose for their server writes them.
- Share or delete: the buttons in an open recording, or "Select". Settings > "Recently deleted" puts one back.
- "Leave samples" deletes them. Then Settings > "This iPhone" has the Face ID lock, alerts, Siri and shortcuts, and the widget.
Not in the samples: "Add to Reminders", "Transcribe again", "Word list", and chapters, which need a recording of about 15 minutes.

PERMISSIONS
Bluetooth to reach the pendant, the camera to scan the server's code, the local network if the server is in the same home. Each is asked for when it is first needed. Notifications and Face ID are asked for only when the user turns on an alert or the lock, and the app works without them.

BACKGROUND MODES
- bluetooth-central: the pendant records all day and stops when full, so the app copies recordings while it is in the background.
- audio: a recording goes on playing when the user leaves the app.

RECORDING AND CONSENT
The pendant records, not the iPhone: the app never uses the microphone. Before the first pairing the app says that the pendant records other people too and that asking them is up to the wearer, and goes on only after "Agree and connect". The app says when the pendant's recording is off.

PRIVACY
We run no server and receive no data. The server is the user's own, on their computer, at an https address they pair by scanning its QR code, the camera's only use. If they set it to use a company's language model, the app names that company and asks before the first question goes to it. Settings > "Who gets your words" shows who gets them. The privacy policy is in Settings.

ABOUT
For people who own this pendant. Free, open source, no purchases, ads or tracking, and the same in every region. External services: none of ours; only what users set up on their own server. An independent project, not affiliated with Limitless or Meta; the name only says which pendant it works with. Tested on an iPhone 18 Pro with iOS 27.0.1, and on iOS 18, 26 and 27 in the simulator.
```

Before each submission, open the samples on a Release build and follow these steps. When the app gets a new feature, the samples have to show it, and this text has to name it.
