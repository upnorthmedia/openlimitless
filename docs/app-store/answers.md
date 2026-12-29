# The answers Apple asks for

What to answer in App Store Connect, and the fact in the app behind each answer. **The privacy label, the export answer and the EU trader answer are statements the account's owner makes.** This page proposes them and nobody saves them without the owner's yes.

If a fact here changes, the answer changes with it, in the same pull request.

## Privacy label

Proposed: **Data Not Collected**.

Apple [defines "collect"](https://developer.apple.com/app-store/app-privacy-details/) as sending data off the device in a way that lets the developer or their partners read it for longer than a request takes. A partner is somebody whose code is in the app.

| What leaves the iPhone | Who can read it | Does the project or a partner get it? |
| --- | --- | --- |
| Recordings, corrections, names, searches and questions | The server the person runs and connected | No |
| Words, once the person set their server to use a company's language model | That company, chosen and paid by the person | No. The server sends them with the person's own key, and no code of that company is in the app. |
| A to-do added to Reminders, or a recording that is shared | Wherever the person sends it | No |
| The iPhone's own backup | Apple, for the person | No |
| Crash reports and usage statistics, from people who let iOS share them with app developers, and from everybody in TestFlight | Apple, which shows them to the developer | From Apple, by the person's own iOS setting. Nothing in the app collects or sends them. |

The app has no analytics, no ads, no accounts and no third-party code that sends anything. `PrivacyInfo.xcprivacy` says the same: no tracking and no collected data. [The privacy policy](../privacy.md) has every detail, and the label may not say less than it does.

## Export compliance

Proposed: **the app uses no encryption that needs documents**, which `ITSAppUsesNonExemptEncryption = false` in `App/Info.plist` says with every build, so App Store Connect doesn't ask again.

The app encrypts nothing with code of its own. It uses only what iOS brings: https to the person's server, the Keychain, and SHA-256 from CryptoKit to compare pages. The server is a separate program and isn't part of the app.

## EU trader status

Apple asks every developer whether they are a trader under the [Digital Services Act](https://developer.apple.com/help/app-store-connect/manage-compliance-information/manage-european-union-digital-services-act-trader-requirements), also when the app isn't sold in the EU. There is no proposal here, because it depends on the owner and not on the app.

- For "not a trader": the app is free and open source, with no purchases, ads or paid service behind it.
- For "trader": Apple says that a business status, or making the app in connection with one's trade or profession, suggests it.
- A trader's address, phone number and email are shown on the page in the EU. Without one, the page says that EU consumer rights don't apply to the contract.

## Age rating

Every question gets **No** or **None**, which makes **4+**.

| Apple asks about | Answer | Why |
| --- | --- | --- |
| Parental controls, age assurance | No | The app has neither. |
| Unrestricted web access | No | Links open in the person's browser, and the app has no browser. |
| User-generated content, social media, messaging and chat | No | Nobody sees another person's recordings in the app. Sharing uses iOS's share sheet. |
| Shared location | No | The app reads no location. |
| Advertising | No | There is none. |
| Mature themes, sexuality, violence | None | The app brings no content except its sample recordings: breakfast, a car repair and three reminders. |
| Medical or wellness | None | It gives no advice. |
| Gambling, contests, loot boxes | None | There are none. |

It isn't made for kids, and nothing overrides the rating.

## The rest

| Question | Answer |
| --- | --- |
| Content rights: does it contain or show third-party content? | No. The sample recordings are computer-generated and the font is under the SIL Open Font License. |
| Sign-in required for review | No. [The review notes](../app-review.md) open the sample recordings instead. |
| Regulated medical device | No |
| Price | Free, with no in-app purchases |
| Release after approval | By hand, so the owner chooses the day |
