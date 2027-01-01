# Wordfob in the App Store

What stands on Wordfob's page in the App Store, and what Apple gets to review it.

- [The words, the keywords and the pictures](page.md)
- [The answers on privacy, export, traders and age](answers.md)
- [The notes for Apple's reviewer](../app-review.md)
- [The support page](../support.md) and [the privacy policy](../privacy.md), which the store page links to

App Store Connect has no other source: change a text here first, then there.

## Each version

1. **Send the build** with [`scripts/release`](../release.md). The one in TestFlight serves the App Store too.
2. **Look through these pages** and through [the review notes](../app-review.md). A new feature may change the description, a picture, the privacy label or the notes.
3. **Fill in the page** in App Store Connect > Apps > Wordfob, under the version. Choose the build. From the second version on, say what's new.
4. **Attach the video** under App Review Information. It shows a real iPhone pairing with the real pendant, filmed by a camera, which Apple [requires of an app that needs hardware](https://developer.apple.com/help/app-review/before-submitting-for-review/complete-review/). It isn't in this repository. Look at every second of a new one: nothing on the phone may show a real recording's title, words or names.
5. **Ask the owner** to read the page as people will see it, and to give the answers that are theirs.
6. **The owner submits it.** Nobody else does.
7. **The owner releases it.** With "Manually release this version" chosen, an approved version waits as Pending Developer Release until someone presses **Release This Version**. That takes a person signed in as Account Holder, Admin or App Manager, because the key for uploads can't do it. The [public page](https://apps.apple.com/app/wordfob/id6852447951) can take up to 24 hours to appear. For 1.0 it took about 2.

If Apple refuses something, its words are under App Review in App Store Connect. Fix what they name, and answer there.

## People outside the project

TestFlight's external testing takes up to 10,000 people, and Apple reviews the first build of each version for it. It uses the same notes and the same video. In App Store Connect > TestFlight:

- **Beta App Description**: the first two paragraphs of [the description](page.md#description).
- **Feedback Email**: the address on [the support page](../support.md).
- **What to Test**: "Connect your pendant, or open the sample recordings. Tell us where a recording didn't arrive, and where the app said something you didn't understand. Never send us a recording."

## What Apple's guidelines ask, and where it's met

| Guideline | Where it's met |
| --- | --- |
| [2.1](https://developer.apple.com/app-store/review/guidelines/#app-completeness) A reviewer can try every feature | "Try sample recordings" on the first screen and in Settings. [The review notes](../app-review.md) ask Apple to accept it as the demo mode and name the few things it leaves out. |
| [2.1](https://developer.apple.com/help/app-review/before-submitting-for-review/complete-review/) A filmed video of the app with its hardware | Attached under App Review Information. The notes say what it shows. |
| [2.3](https://developer.apple.com/app-store/review/guidelines/#accurate-metadata) The page is accurate | [The description](page.md#description) says what needs a pendant, a server and a language model. The pictures are the app's own screens. |
| 2.3.7 No other product's name in the name, subtitle or keywords | [They have none](page.md). |
| 2.4.1 An iPhone app runs on an iPad | It opens there in a window the size of an iPhone, and the sample recordings open too. |
| [2.5.4](https://developer.apple.com/app-store/review/guidelines/#software-requirements) Background modes only for what they're for | Bluetooth copies recordings from the pendant, and audio plays them. The notes say so. |
| 2.5.14 Consent, and a clear sign of recording | Before the first pairing, a page says that the pendant records other people too, and goes on only after "Agree and connect". The iPhone itself never records. Recordings and Settings say when the pendant's recording is off. |
| [4.1(c)](https://developer.apple.com/app-store/review/guidelines/#copycats) Not another developer's name or icon | The name and the icon are Wordfob's own. |
| [5.1.1](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage) A privacy policy in the store and in the app | [The policy](../privacy.md) is linked on the page and in Settings > Privacy, beside "Recording other people". |
| [5.1.2](https://developer.apple.com/app-store/review/guidelines/#data-use-and-sharing) A yes before anything goes to an outside AI | Before the first question goes to a company, the app names it and asks. Settings > "Who gets your words" shows who gets transcripts through the server's own settings. |
| [1.5](https://developer.apple.com/app-store/review/guidelines/#developer-information) An easy way to reach the developer | [The support page](../support.md) starts with an email address. |
