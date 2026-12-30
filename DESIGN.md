# Design

One design for the iPhone app and the web app. Each rule here comes with its reason, so you can tell when it stops applying.

- `design/tokens.css` holds the web's colors, type, spacing, radii and focus ring, and loads the font from `design/fonts/`.
- `design/specimen.html` draws every token and component. Open it in a browser, no build needed.
- `design/logo/` holds the mark, the app icon and the favicon.
- The iPhone app reads none of these files. It has its own copy of the font in `App/Pendant/Look/Fonts` and of the colors in `App/Pendant/Assets.xcassets`, and this document says where each goes.

The product's name is not decided here. Nothing below depends on it.

## What it should feel like

You wear a pendant all day and it holds private conversations. The app has one job: tell you plainly that your recordings are safe, and find a moment when you need it. So:

- **State before decoration.** The first thing on screen is what's happening and whether you need to do anything.
- **Quiet when all is well.** Nothing celebrates. "Backed up" is plain text and a gray check.
- **It looks like the device it's on.** On iPhone the menu, the bars, the sheets and the alerts are Apple's. On the web it means native controls, plain rows and one kind of filled card. The brand is the four colors of the logo and one font.
- **When comes first.** People remember a conversation by its time, so on iPhone every screen has one narrow column for it, and all words start at the same edge beside it.

## Voice

Write to one person, as "you", in sentences you'd say out loud.

| Rule | Write | Not |
| --- | --- | --- |
| Say what's happening | Looking for your pendant | Scanning for devices |
| Give the consequence | It stops recording when it's full. | Storage critical |
| Give the next step | If iPhone asks to pair, tap Pair. | Pairing required |
| Name the likely cause | It may still be paired to another phone. | Connection failed (error 14) |
| Say what still works | You can still play it. | Transcription error |

- Use sentence case everywhere, buttons and headings included.
- A title or status has no period. A sentence under it does.
- Use contractions: "it's", "didn't", "can't". The six fixed labels below keep their exact words.
- No exclamation points, no "please", no "oops", no apology. Someone who has just lost audio needs facts.
- Buttons are a verb and its object: "Connect pendant", "Stop looking", "Sync now". Never "OK" or "Submit".
- Name the device from where the reader is: "this iPhone" in the iPhone app, "your iPhone" on the web, where "this" would be false.
- Never say something is safe, saved or backed up until it is.

Use one word for each thing:

| Word | Means | Don't use |
| --- | --- | --- |
| pendant | what you wear | device, wearable |
| recording | one stretch of audio | file, memory, clip |
| sync | pendant to iPhone | download, import |
| back up | iPhone to your server | upload, sync |
| your server | the computer you run | the cloud, backend |
| transcript | the words of a recording | text, notes |
| cleared | removed from the pendant after a verified copy | deleted, freed |
| held up | recorded, but the pendant keeps leaving it out of its syncs | stuck, lost |
| deleted | hidden everywhere, and can be put back for 30 days | removed, archived, in the trash |
| erased | gone, and nobody can put it back | purged, wiped |
| backup | the copy your server makes of everything it has | snapshot, dump |
| device | a phone or a browser that your server lets in | client, session |
| correct | put other words in place of what was heard | edit, fix, change |
| to-do | what somebody still has to do. The web app says "action item" | task, reminder |

"Page" is how the pendant stores audio. It appears on screen only in Sync history, which counts the pages each sync copied and cleared, and on the web app's Server page, which says how much room they take.

### Fixed status words

The iPhone app and the web app use these six labels exactly, letter for letter. People will search for them, read them out and compare two screens.

| Label | Show it when | The line under it |
| --- | --- | --- |
| Backed up | your server has confirmed every saved byte | when: "Today at 9:05 AM" |
| Backing up | an upload is running | the count, "3 of 14 recordings", and progress |
| Waiting to back up | something is left to send and nothing is being sent | how many recordings are only on this iPhone, and what it's waiting for |
| Server not reachable | the server didn't answer | what to check, and that the app keeps trying |
| Transcript not ready | the transcript is queued or being made, or the server doesn't have the recording yet | that it will appear, and that you can play the recording now |
| Could not transcribe | the server tried and gave up | that you can still play the recording |

- The label stands alone. Put times and counts on the line under it, never inside it.
- Count recordings, not pages or bytes. That's the unit in the list below, and a recording counts once all of it is confirmed.
- After a try failed, keep its label until the server confirms something from a new one. Showing "Backing up" for a try that fails moves the rows under it and back.
- If everything is already confirmed and the server goes away, keep "Backed up" and its time. It's still true.
- "Server not reachable" is about the server, so it appears once per screen. The recordings say "Waiting to back up".
- With no server set up, show none of these, and no search field. On iPhone, Search says it needs a server and leads to Settings.
- They are about recordings. Your server's own backups say "Last backup", "Last good backup" and "The last backup failed" instead, so nobody takes one for the other.

## Color

The logo's four colors are the whole palette. No other hue is added, except the green and red below, which each say one thing.

| Name | Value | In light | In dark |
| --- | --- | --- | --- |
| Ink | `#1e2435` | words, and the iPhone's bands | the page |
| Tile, from the dark icon | `#323b55` | the track in a band | the iPhone's bands, the web's cards |
| Cream | `#f6f3ec` | the page, and words on a band | words |
| Amber | `#ffb938` | what you act on and where you are | the same, and anything you can press |

- **Ink, tile and cream are surfaces.** Gray is for details only: `#5c6070` on cream, `#b9b8b6` on ink.
- **Amber is what you act on and where you are.** On iPhone that's a to-do, the play button, the line or chapter that is playing, the open tab, a search match and the hours you recorded. On the web it's a search match in light, and in dark also what you can press. Nothing is amber for decoration, and no person is.
- **Amber is 1.54:1 on cream, so it's never words there**, and never the only sign. On a cream page it's a fill with ink words on it.
- **What you can press is ink on cream and amber on ink.** On cream that's the color of the words too, so color alone can't say "press this". Web links and the times in a web transcript are always underlined. Buttons have a filled or outlined shape, or on iPhone, where some are only words, semibold type. Rows and search results have a chevron.
- **Green means a live connection right now, and nothing else.** If a finished backup were green too, a glance at the screen couldn't tell you whether the pendant is connected.
- **Red means act now or lose something**: the pendant is about to stop recording, or recordings can't be saved. A problem that costs you nothing yet gets a plain triangle and, if you can fix it, a button. "Server not reachable" isn't red, because the recordings are still on the phone and the app keeps trying.
- **Pale gray and amber** sit behind words in a transcript: gray for the word being spoken, amber for a search match.
- Color is never the only sign. Green comes with "Connected", red with a sentence, what is playing says "Playing" to VoiceOver, and both highlights have a second mark.

### Web

Roles are in `design/tokens.css`. Each has a light and a dark value and follows the system setting.

Contrast is measured with the WCAG 2.2 formula and rounded down. Text needs 4.5:1. Icons, control edges and the focus ring need 3:1. The specimen recomputes these from the tokens, so if the two disagree, this table is out of date.

| Color | Background | Light | Dark | Needs |
| --- | --- | --- | --- | --- |
| `text` | `bg` | 13.94 | 13.94 | 4.5 |
| `text` | `surface` | 12.72 | 10.01 | 4.5 |
| `text` | `spoken` | 11.06 | 7.60 | 4.5 |
| `on-match` | `match` | 9.01 | 9.01 | 4.5 |
| `text-secondary` | `bg` | 5.63 | 7.79 | 4.5 |
| `text-secondary` | `surface` | 5.14 | 5.59 | 4.5 |
| `accent` | `bg` | 13.94 | 9.01 | 4.5 |
| `accent` | `surface` | 12.72 | 6.47 | 4.5 |
| `accent` | `fill` | 11.50 | 4.59 | 4.5 |
| `on-accent` | `accent` | 13.94 | 9.01 | 4.5 |
| `live` | `surface` | 4.45 | 5.31 | 3 |
| `danger` | `bg` | 5.38 | 6.29 | 4.5 |
| `danger` | `surface` | 4.91 | 4.51 | 4.5 |
| `border` | `bg` | 3.56 | 4.78 | 3 |

- `line` is only 1.30 on `bg` in light and 1.61 in dark, on purpose. It only separates rows that spacing already separates. Never use it as the edge of a control.
- Use only the pairs above. A new pair goes in this table and in the specimen first.
- Words on a match use `on-match`, never `text`. The match is amber in dark mode too, where `text` is 1.54:1 on it.
- Web green and red are darker in light mode than Apple's, which don't reach 4.5:1 on cream.

### iPhone

Use the named colors from `App/Pendant/Assets.xcassets`, and the system's own green and red. `AccentColor`, `OnAccent`, `Amber` and `OnAmber` have the values of `accent`, `on-accent`, `match` and `on-match` on the web, so change both together. Never put a hex value in the code. The grays, the lines and the unplayed part of the player have a stronger shade for Increase Contrast.

`.page()` and `.band()` say which colors hold on them, so what stands there uses `.primary` for words, `.secondary` for details and `.tertiary` for lines, and system parts such as a progress bar follow. A band is dark on a light page too.

| Role | SwiftUI |
| --- | --- |
| The page | `.page()`: `Page`, with `Words`, `Details` and `Hairline` |
| The band that opens a day or a page | `.band()`: `Band`, with `Words` and `BandDetails` |
| What is left to do | `.amberBand()`: `Amber`, with `OnAmber` and `AmberDetails` |
| Things you can press | the default tint, which `PendantApp` sets to `AccentColor`: ink on the page, amber on a band and in dark mode |
| Words on a filled button | `Color(.onAccent)`, through `.filledButton()` |
| A second button, or one that isn't pressing | `.outlinedButton()` |
| A button that is only words | the default tint or the words' own color, semibold, with a line under it when nothing else says that it can be pressed |
| A switch that is on | `.green`, which `PendantApp` sets |
| Live connection | `.green`, on the icon |
| Act now | `.red`, on the icon |
| Where the audio is | an edge in `Color(.amber)` at the left of the screen |
| Word being spoken | `Color(.spoken)` behind it, with an underline in the color of the words |
| Search match | `Color(.amber)` behind `Color(.onAmber)` text, semibold |
| Both at once | the search match, plus an underline in `Color(.onAmber)` |

Contrast, computed from the catalog. The last two rows are the system's colors in iOS 26.

| Color | Light | Dark |
| --- | --- | --- |
| `Words` on `Page` | 13.94 | 13.94 |
| `Details` on `Page` | 5.63 | 7.79 |
| Cream on `Band` | 13.94 | 10.01 |
| `BandDetails` on `Band` | 8.23 | 6.30 |
| `Amber` on `Band` | 9.01 | 6.47 |
| `OnAmber` on `Amber` | 9.01 | 9.01 |
| `AmberDetails` on `Amber` | 5.45 | 5.45 |
| `AccentColor` on `Page` | 13.94 | 9.01 |
| `Words` on `Spoken` | 11.06 | 7.60 |
| `Unplayed` on `Band` | 3.65 | 3.13 |
| `.green` on `Page`, on `Band` | 2.00, 7.64 | 7.64, 5.48 |
| `.red` on `Page`, on `Band` | 3.22, 4.50 | 4.50, 3.23 |

What we do about the low ones:

- **Red and green go on the icon, and the words beside them stay in the words' color.** Small red text on cream is 3.22:1, on the one message you must not miss.
- **The green icon stands on a band, and never alone.** The word "Connected" beside it carries the meaning.
- **A switch that is on is green, as in iOS's own Settings, not the accent.** iOS draws its knob in white, which is 1.71:1 on amber.
- **The amber edge is 1.54:1 on cream, so it never stands alone.** The chapter that is playing is semibold too, and in a transcript the word being spoken has its own mark.
- **Every filled button uses `.filledButton()`**, never `.borderedProminent` by itself. It's Apple's filled style with the label in `OnAccent`, or in `.secondary` while the button is disabled and its fill is gray. On its own iOS writes the label in white, which can't be read on amber. At accessibility sizes its corners are tighter, because a label on two lines runs into the round ends.
- **An outlined button is the one style we draw.** A second fill beside the filled button would compete with it, and on a band it would look like a card.

## Type

Both apps use [Radio Canada](https://github.com/cbcrc/radiocanadafonts), drawn for Canada's public broadcaster and the font of the logo's name. It's plain enough for times and statuses, its digits line up, and it looks the same on every computer.

**On iPhone** it's for the words the app draws. The menu, the bars, alerts, the keyboard and iOS's own pages keep Apple's font.

- `App/Pendant/Look/Fonts` holds three files: Regular, SemiBold and Bold. iOS uses its own font for letters they don't have.
- Set it with `.font(_: AppType)`, such as `.font(.rowTitle)`. Each size stands beside the text style it grows with, so Dynamic Type works. Never use `.custom` or a size in points elsewhere. The one other fixed size is the play symbol, which is a control and not text.
- iOS makes only its own font heavier for Bold Text, so `AppType` takes the next weight then.
- iOS puts a narrow space before "PM", which Radio Canada doesn't have. Write a time with `clockTime`, which takes the font's own space.

**On the web** it comes with the app:

- `design/fonts/` holds two files, each with weights 400 to 600: Latin, 20 KB, and extended Latin, 23 KB. The second downloads only when a page shows a letter from it. Serve both with the app, never from another site.
- Letters in neither file, such as Greek, Cyrillic, Chinese, Japanese and Korean, use the reader's system font: SF on Apple devices, Segoe UI on Windows, Roboto on Android, with Noto Sans, Helvetica Neue and Arial behind them. The list names fonts instead of using `system-ui`, which on some Windows languages picks a font drawn for a different script. Apple doesn't license SF as a web font, so never bundle it.
- Words show in the system font until Radio Canada has loaded, so a slow connection never hides them. Line heights are fixed, so only the line breaks can move.
- It's under the SIL Open Font License, which lets us bundle it. Keep `OFL.txt` beside the files.

| Role | Web token | Web | Use |
| --- | --- | --- | --- |
| Title | `--type-title` | 28px semibold | the page |
| Section | `--type-section` | 20px semibold | days, sections, messages |
| Headline | `--type-headline` | 16px semibold | card titles, row times, buttons |
| Body | `--type-body` | 16px | everything else |
| Reading | `--type-reading` | 18px, 1.65 line height | transcripts |
| Secondary | `--type-secondary` | 14px | details |
| Small | `--type-small` | 13px | notes beside a control |
| Code | `--type-code` | 16px monospaced | pairing codes, server addresses |

| Role | `AppType` | iPhone, in pt | Grows with | Use |
| --- | --- | --- | --- | --- |
| Today | `.dayName` | 36 bold | `.largeTitle` | the first day |
| Page | `.pageName`, `.earlierDay` | 27 and 26 bold | `.title` | what a page is about, an earlier day |
| Section | `.section` | 20 semibold | `.title3` | chapters, messages |
| Row title | `.rowTitle` | 17 semibold | `.headline` | a recording's title, the open tab |
| Words | `.words` | 17 | `.body` | a summary, a row in Settings |
| Said | `.said` | 17.5 | `.body` | transcripts |
| To do | `.toDo` | 16 semibold | `.callout` | what is left to do |
| Snippet | `.snippet` | 16 | `.callout` | the words a search found |
| Detail | `.detail`, `.detailStrong` | 15, regular or semibold | `.subheadline` | the time column, the recap, names, buttons |
| Small | `.small`, `.smallStrong` | 13, regular or semibold | `.footnote` | lengths, "Said 4:10 PM", the names of groups |
| Hour | `.hour` | 12 | `.caption2` | under the day strip |

- **Two weights on the web, regular and semibold.** The iPhone has bold too, only for the name of a day or a page. More would ask the reader to rank things the layout already ranks.
- **No letter spacing changes.** Radio Canada is spaced for reading. Tightening small text makes it harder to read.
- **No all-caps labels.** They're slower to read, and a heading that needs a second heading above it needs rewriting.
- **Digits line up.** Use `.monospacedDigit()` or `tabular-nums` for times, lengths and counts, so a running clock doesn't jitter.
- On the web, transcripts stop at `--measure`, 65 characters. Longer lines make it easy to lose your place.
- Nothing is smaller than 13px on the web.

## Spacing, shape and layout

### iPhone

- **One column for when.** `Ledger` puts a column of 76 pt at the left, a gap of 14 pt and the words beside it. It says when something was, who said it or what a group is. A recording, a to-do, a chapter, a line somebody said, a search result and a row in Settings all start at the same two edges.
- **Bands, not cards.** A band runs from edge to edge, also when the phone is turned, without corners, border or shadow. The ink one opens a day or a page and starts behind the clock. The amber one holds what is left to do, once for a day or a recording. Everything else stands on the page.
- The margin is 20 pt on both sides (`Grid`). Between rows is one hairline that starts at the margin.
- At accessibility sizes the column goes above its words, and the page is one column.

### Web

Spacing is 4, 8, 12, 16, 24, 40 and 64 px, as `--space-1` to `--space-7`. The steps widen as they grow, so a gap inside a group never looks like a gap between groups.

- 4 and 8 inside a line or a pair, 12 and 16 inside a component, 24 between components, 40 and 64 between parts of a page.
- Radii: 3px behind a word, 8px on controls, 12px on the card, fully round for player buttons and progress.
- **One kind of filled card**, for status. Recordings, results and messages sit on the page, split by space and hairlines. If every row were a card, status would stop standing out.
- On a phone-width page everything is one column. From 64rem wide, the web app may put the list beside the open recording, and the Server page has two columns. Below that, the list and the recording are separate pages, and the Server page is one column.

**No shadows and no gradients** in either app. On the web nothing floats, so nothing needs to look like it does. On iPhone only the menu and the bars float, in the system's glass, which brings its own edge.

## Navigation on iPhone

The menu is the system's `TabView`, never one we draw. iOS 26 floats it in glass and iOS 18 draws its standard bar, and both bring VoiceOver, large text and new looks for free.

| Screen | Holds | Icon |
| --- | --- | --- |
| Recordings, first | what the pendant needs from you, if anything, then the days. Today has its hours, its recap and its to-dos in the open. The switch for recordings without words, if there are any, is under the first day | `waveform` |
| Settings | the pendant with its storage and sync, then the server, its backup and the word list, then this iPhone, then privacy with what was deleted | `gearshape` |
| Search, with the `.search` role | the field, what it found and the offer to ask | `magnifyingglass` |

- **Each screen opens with a band that names what's there**: "Today", "Connected", "Found in 3 recordings". The menu already says which screen it is, so no other title does. Hide the navigation bar with `.mainScreen()`, which keeps the title for VoiceOver and for the way back. iOS 18 keeps the bar in Search, because the search field is in it.
- **The menu holds the search field from iOS 26 on.** iOS 26 puts it there by itself, and it waits for a tap. iOS 27 does so only if choosing Search also starts a search, which `.tabViewSearchActivation(.searchTabSelection)` asks for. Closing that search goes back to the screen before it.
- **Nothing shows through the clock.** The ink of the bands goes on behind it on every page (`.inkBehindClock()`), so the clock is always white. iOS 26's soft edge alone leaves both the clock and the row unreadable.
- **Pages opened from there** have an ink bar with a small title, never a large one (`.inkBar()`). A page with a band of its own lets that go on under the bar (`.inkBehindBar()`).
- **On those pages a note is gray.** What a section means stands under its rows as a `PageNote`, and an empty field says what belongs in it in the same gray (`prompt: .prompt("Name")`). The third color of a page is for lines, and too pale for words and arrows.
- **A recording hides the menu.** The player takes its place.
- **Picking recordings starts at the first day.** With no bar to hold it, Select stands across from its name. While you pick, a bar takes the menu's place: Cancel, how many are picked, the trash can and the Share symbol. The arrows go, because a row then leads nowhere. It's the system's toolbar, so its glass is too. In dark mode the checks sit on the system's gray, because iOS draws them in white, which is 1.71:1 on amber.
- Pulling down on Recordings syncs. Settings has the same as a button, for people who can't use the gesture.

### What needs you

Recordings opens on your recordings, so the pendant's state is one tap away in Settings. What makes up for it is one part at the top of the first band, which appears only for these, the most urgent first:

1. Your saved recordings can't be read or written.
2. No pendant is connected or being looked for, or Bluetooth or pairing has a problem.
3. Recording is off.
4. The pendant's storage is over 80%.
5. Some audio hasn't arrived, or the last sync stopped early.

- It uses the words and the button of the pendant's band in Settings. Pressing the rest of it opens Settings.
- There's never a second one. Settings has the rest.
- A pendant that is being looked for or is connecting shows nothing here. It's out of range most of the day.
- With no recordings yet, the same words and button are the whole band.

### What the app says and asks about privacy

- **Before the first pendant is connected**, a page says that it records other people too, where recordings go and that asking people is up to the wearer. It comes once, after "Connect pendant" and before iPhone's own sheet. It has one filled button, "Agree and connect", which stays in view at the largest text, and Cancel in the bar.
- **Before a question goes to a company**, the page where the answer will be names the company and says what it would get. "Send question" is filled and "Don't send" goes back. A yes counts for that company only. The company is written as its host name, which is what the server knows, so nobody is told a name we guessed. It never gets a hyphen at the end of a line, which would be another name.
- **The web app asks the same** on the page called "Answer". After a yes, a line under the offer to ask says where questions go, with "Stop sending" beside it. It stands there and not on the Server page, because the yes is this browser's and the line is read before each question.
- **Settings shows who gets the words now**, and asks the server each time it opens. When the server can't be reached, the page says that this is what it said last.
- Say what is sent by whom. The server sends transcripts by its own settings, and a yes in the app changes only questions. Don't let the switch look as if it stopped both.
- These pages state facts in plain text. They have no warning color, because nothing is lost.
- A row that opens a web page ends in `arrow.up.right`, not a chevron.

### Sample recordings

Someone without a pendant or a server can open made-up recordings, with a button under "Connect pendant" while there are no recordings yet, and at the end of Settings.

- **They are the app's own screens under one line that always says "Sample recordings"**, with "Leave samples" at its end. Nobody may take a sample for something the pendant heard, so the line stays on every screen, in a recording too.
- The line is in the ink of the bands, so it reads as part of the page under it, and not in glass, because nothing scrolls under it. Its text stops growing at the second accessibility size, or it would take the room the samples need.
- They open without the page about recording other people, because they record nobody. "Connect pendant" still shows it afterwards.
- Leaving needs no confirmation. Nothing of yours is in there.
- Settings has no server there, only a sentence on where transcripts come from.
- What the app can do works there: asking, sharing, deleting and saying who speaks too. The titles, summaries, recap and answers are written in advance.
- What would do nothing there, or outlive the samples, is left out: "Add to Reminders", whose link would lead nowhere, "Transcribe again", the word list, and the switches under This iPhone.
- A link, a tapped alert, the widget and a shortcut are about the real app. They leave the samples first.
- The lock covers the samples too.

### The lock

Settings turns it on, under This iPhone, and asks for Face ID, Touch ID or the passcode both to turn it on and off. Then the app is locked at every start and each time somebody leaves it.

- **Whatever isn't a clear yes keeps it locked.** A wrong face, a closed question, an iPhone without a passcode and a setting that can't be read all count as no.
- **The cover is a window over everything the app shows**, sheets and dialogs included. It's up before iOS takes the picture for the app switcher, and again before the first screen is drawn. It says "Wordfob is locked" and nothing about what's under it, not even that there are recordings.
- The question comes by itself, once each time the app comes to the front. After a no, "Unlock Wordfob" asks again.
- A link, a tapped alert, a shortcut, a recording that is about to play and iOS's own page for setting up the pendant wait behind the cover, and go on after the unlock.
- **The lock covers what the app says elsewhere too.** An alert says only "Something needs you. Unlock Wordfob to see it in Settings.", the widget says "Wordfob is locked", and Siri doesn't say how a sync went. VoiceOver says no announcement either (`AppLock.announce`).
- A recording that plays goes on when somebody leaves the app, as it does without the lock.

### Alerts

They are for what goes wrong while nobody looks: the pendant's storage is over 80% after a sync, nothing synced for a day, or nothing was backed up for a day. All are off until somebody turns one on, which is when iOS asks for notifications.

- The title says what happened and the text what it costs and what to do, in the words of the pendant's band. Nothing in one says what was recorded.
- **One alert for each time something goes wrong**, not one a day. It goes away by itself once all is well.
- A server that no longer accepts this iPhone is told at once, because waiting doesn't help.
- Tapping one opens Settings.
- An alert that can't come isn't offered: "Backup failing" is there only with a server, and while iOS keeps notifications off the switches can't be moved and a note above them says why.

### The widget and shortcuts

- The widget says what the app knew last: the pendant's battery, the last sync and the backup's status word. Small and medium sizes hold the same three. Tapping it opens Settings.
- It uses the app's words, symbols and system colors. A battery level older than a day isn't shown, because a pendant lasts only a few.
- The shortcuts are "Sync now", "Search recordings" and "Play the latest". Siri answers in one sentence, in the app's own words.
- iOS doesn't show what goes wrong in a shortcut that opens the app, so the app shows it: Recordings when there is nothing to play, and the switch in Settings while shortcuts are off.
- Both are on from the start, because nothing happens until somebody adds the widget or runs a shortcut. Each has a switch.

### Glass

- **Glass is the system's, for what floats over content you scroll: the menu, the bar that takes its place and the buttons in a page's bar.** Nothing we draw gets it. The player stands at the foot of the page in ink, so words never show through it.
- Never set a color, blur or opacity on it. Then Reduce Transparency and Increase Contrast turn it solid by themselves.
- In light mode the buttons in an ink bar are pale with ink symbols on iOS 26. That's the system's choice for a light page, and it reads well, so leave it.

## Logo and app icon

The mark is the pendant itself: a cord, open at the bottom, and the disc hanging below it. The disc is amber.

| File in `design/logo/` | Use it for |
| --- | --- |
| `mark-light.svg`, `mark-dark.svg` | the mark in two colors, on a page in light or dark mode |
| `mark-one-color.svg` | the mark in one color. It takes `currentColor`, so put it in the page as inline SVG |
| `mark-small-light.svg`, `mark-small-dark.svg`, `mark-small-one-color.svg` | the same three at 24 px and below, drawn heavier so the cord doesn't thin out |
| `app-icon.svg`, `app-icon-dark.svg`, `app-icon-tinted.svg` | the iPhone's icon |
| `favicon.svg` | browser tabs. It follows light and dark mode itself |

- **The files hold no lettering.** Beside the mark, write the name as text in Radio Canada semibold, with a gap about as wide as the disc.
- Keep that much space clear on every side. Never draw the mark smaller than 16 px.
- In the light colors the disc is 2.83:1 on `bg` and 2.59:1 on `surface`, too low for a mark that has to be seen. On a cream page, use the one-color mark. On ink or tile, use the dark colors.
- One color means the color of the words around it. Never tilt or outline the mark, give it a shadow or swap its colors.
- The web app shows the mark once, in its header, as `mark-small-one-color.svg` at 24 px. The iPhone app shows it as its icon, beside the state of your pendant in Settings and on the cover of the lock, where `PendantMark` draws it.
- **App icon:** the mark on an ink tile, `#1e2435`. The dark icon's tile is lighter, `#323b55`, so its edge still shows on a dark home screen. The tinted one is gray, because iOS adds the color. iOS rounds the corners, so the files are square and have no transparency.
- The PNGs in `AppIcon.appiconset` are drawn from these files. After changing one, draw all three again from the repository's root:

  ```sh
  for look in "" -dark -tinted; do
    rsvg-convert -w 1024 -h 1024 "design/logo/app-icon$look.svg" |
      magick - -alpha off -strip "App/Pendant/Assets.xcassets/AppIcon.appiconset/AppIcon$look.png"
  done
  ```

## Icons

- **iPhone:** SF Symbols.
- **Web:** [Lucide](https://lucide.dev), under the ISC license. Apple's terms keep SF Symbols to apps on its own platforms. Copy the icons in, don't load them from another site, and keep the license notice with them.
- An icon supports words. It stands alone only in the player and as the share, trash can and More buttons in a recording's bar, where Apple's apps have the same ones. There it has a spoken label.
- On iPhone a row in Settings has no icon. Its words are enough, and a column of icons would take the place of the one that groups them.

| Meaning | SF Symbol | Lucide |
| --- | --- | --- |
| Connected | `checkmark.circle.fill`, green | `circle-check`, green |
| Looking, connecting | `circle.dotted` | `circle-dashed` |
| Problem | `exclamationmark.triangle` | `triangle-alert` |
| Backed up | `checkmark` | `check` |
| Backing up | `arrow.up` | `arrow-up` |
| Waiting to back up, Transcript not ready | `clock` | `clock` |
| Server not reachable, Could not transcribe | `exclamationmark.triangle` | `triangle-alert` |
| Encrypted | `lock` | `lock` |
| Opens a page | `chevron.right`, small and `.secondary` | `chevron-right` |
| Asks who a speaker is, or changes it | | `chevron-down` |
| "This is me" and a line, on and off | `checkmark.square.fill`, `square` | the browser's checkbox |
| Back to the list | drawn by `NavigationStack` | `chevron-left` |
| Unfolds what's under it | `chevron.down`, `chevron.up` when open | `chevron-down`, turned over when open |
| No recordings, no words in one | `waveform` | `audio-lines` |
| Search | `magnifyingglass` | `search` |
| Ask, No answer found | `questionmark.bubble` | `message-circle-question-mark` |
| Play, pause | `play.fill`, `pause.fill` on an amber disc | `play`, `pause` on a filled circle |
| Add to Reminders | `plus`, before the words | |
| Share | `square.and.arrow.up` | `share` |
| Correct words | `pencil` | |
| More | `ellipsis` | |
| Transcribe again | `arrow.clockwise` | |
| Other people in a recording | `person.2` | |
| Opens the browser | `arrow.up.right` | |
| Notifications are off | `bell.slash` | |
| Skip 15 seconds | `gobackward.15`, `goforward.15` | `rotate-ccw`, `rotate-cw` with "15" inside |

## Components

On iPhone, start from the system component: `List`, `NavigationStack`, `Toggle`, `ProgressView`, `.searchable`. They bring Dynamic Type, VoiceOver and new iOS looks for free. What several screens share is in `App/Pendant/Look`. On the web, start from the matching HTML element.

### The pendant's band and the web's status card

A title, one line of detail, progress if something is running, then at most one button. On iPhone it's the ink band at the top of Settings, with the mark in the time column, then "Storage" and "Sync". On the web it's the one filled card, for your server.

- The title says the state in a few words. The detail says why, or what to do.
- The button is filled when nothing else can happen until you press it, such as "Connect pendant", or when waiting could cost you audio, such as "Sync now" on a nearly full pendant. Otherwise "Sync now" is quiet, and so is "Stop looking".
- While a sync runs, "Sync now" stays in place, disabled. Without it, the rows below would move just as someone presses one.
- Battery is on the line under the title. Its icon turns red at 15% or less when it isn't charging.
- Storage over 80% adds "It stops recording when it's full." in the act-now style.
- Audio the pendant leaves out of a sync gets a plain triangle and says how much it is, in how many syncs, and whether everything else is saved: "About 1 second, missed in 2 syncs. The app keeps trying. Everything else is saved on this iPhone." After three misses over two connections and a day it says "The pendant isn't sending some audio", since another sync probably won't bring it. If the pendant ends every sync there, it says "The pendant stops sending at one point" and what can't be copied: audio recorded after it, or only audio recorded from now on when everything else is saved. When more than one part is held up, the count is the first one's and the line says so: "About 3 seconds, the first part missed in 2 syncs." Red stays for the storage this can fill.
- "Some audio didn't arrive. Sync again to retry." is for a sync that lost something on the way, which says nothing about the pendant.
- When the app connects without the iPhone's accessory setup, the band says what that costs, and "Finish setup".
- The web app has no Bluetooth link to the pendant, so its card is about your server. Phones and browsers are rows on the Server page, because there can be many and each has its own button.
- On the web, "Server not reachable" sits between the search field and the days. On a narrow page with a recording open it's under the player instead, where it stays in view. It has no button, because the page tries again by itself.

### Recording row

The whole row opens the recording, and a chevron at the end says so. Rows are grouped by day: Today, Yesterday, then the full date.

**On iPhone** the time column has when it began and how long it ran. Beside it stand:

- **What it is about**, in `.rowTitle`. It's never cut short.
- **Who spoke**, by the names you gave them, whoever said most first, on one line, or as many as they need at accessibility sizes. You and voices without a name aren't in it, and with nobody to name the line isn't there.
- **How many to-dos were said in it**, "2 to-dos", at the end of that line. It counts what a day's recap lists, also when that recap stands with the day after, so a recording that no recap is about has none.
- **Without a title** the row says why, with its icon: "Encrypted", "Waiting to back up", "Backing up", "Transcript not ready" or "Could not transcribe". When none is true, the length stands there, because it's what tells one recording from another.
- **"Backed up" stands once for a day**, in its band, and not on each row. While something is left to send, the band says how much, "Backing up, 2 left", and the row says that it is one of those, under its names or in place of a title. That means the only copy is still on the phone.
- With no server set up, there's no backup state.

**On the web** the time is the title, because it's how people remember a conversation. The recording's own title goes on a line under it, and the length to the end.

- There's no backup state, because every recording there is on your server. A row whose words can't be read yet says "Transcript not ready" or "Could not transcribe" under its time instead.
- Rows stop at `--measure`, so the length stays near the time it belongs to.

On both:

- **Recordings in which nobody was heard stay out of the list**, or it fills with rows that say only a time. "Show recordings without words" brings them back, and stays as it was left. It's above the rows, where somebody who misses a recording looks first, and only there when there is one to show.
- Only a finished transcript without a single word hides a recording. One that waits for its transcript, could not be transcribed or is encrypted stays, and so does one that has grown since.

### A day and its recap

What happened on a day and what's left to do, between the day's name and its recordings.

**On iPhone** a day opens with an ink band:

- **Today** has its name, how much was recorded, the hours in a strip, then the recap. Pressing a recording in the strip brings its row to your finger. The strip runs from 6 AM to 10 PM, and over the whole day when a recording lies outside that. It's a picture of the rows under it, so VoiceOver reads it as one line, "3 recordings, between 8:02 AM and 5:40 PM", and at accessibility sizes it isn't there.
- **The recap is one sentence to a line**, in the server's own words. The first two show, and "2 more" under "Recap" opens the rest. At accessibility sizes it's one, so a recording still reaches the first screen. Text that doesn't come apart cleanly, such as a list, stays in one piece.
- **What is missing stands under what there is.** While it's being written, that's "Recap not ready". When that failed, it says so and what to check. When only a part is missing, because the day got another recording or your server's days end at another hour, the text stays and the words are "Not all of the recap is ready".
- **An earlier day is one short band** with a line that opens the rest, "Recap and 1 to-do". The page is then mostly its recordings.

**What is left to do is the one amber band of a page.** On iPhone it stands under the day's recap, and on a recording's own page under its summary.

- Each has its words, then "Said 4:10 PM" and "Add to Reminders", in words. Pressing the words opens the recording and plays the moment they were said. One whose recording isn't on this iPhone can't be pressed and isn't offered to Reminders.
- **What was said last comes first**, as with the rows. A day shows one, and "4 more" opens the rest, because a full day can have dozens and the recordings come after them. A recording's own page shows all of its own.

**On the web** the text is in the open and what's left to do is folded under its count, "3 action items", with a small chevron, because the browser's own triangle looks like a play button. They run from the newest recording to the oldest, and in spoken order within one.

- A recap stands with the recordings it's about, even when the server's days end at another hour than yours.
- A day without a recap or to-dos has nothing in their place.

### Player

Position, elapsed and total time, back 15 seconds, play or pause, forward 15 seconds. On iPhone it's an ink band at the foot of the page, in the menu's place, with the position as a thin line along its top edge. On a wide web page the buttons and the position share a line.

- Play is the one filled control, and the largest. On iPhone it's amber.
- On the web, the position is a native range input that announces the time ("0:48"), not a number.
- Draw its track in Firefox, as the specimen does. Firefox's own is nearly white in dark mode, too close to the accent to see how much has played.
- It stays in view while a long transcript scrolls. On the web so do the recording's time and day above it, and on a narrow page the way back above them. On iPhone it's at the bottom, within reach of a thumb, also with no server and so no words above it.

### A recording's page and its summary

**On iPhone** the band has the title, the day and time, the length and who spoke. Under it are two tabs, "Summary" and "Transcript", which stay in view while the page scrolls. Once the band has scrolled away, the title goes on in the bar. Each part begins under them with the same room, wherever you were in the other.

- A recording opens at its summary, and at its transcript when you come for a moment in it: from a search, an answer, a to-do or a link. It also does while there's no summary, and then there are no tabs, because nothing is missing. If your server couldn't write one, that is said above the words.
- The page never changes tabs by itself once you scrolled, played or chose one.
- The summary's sentences come first, then the amber band with every to-do, then "Chapters".
- What is playing has an amber edge at the left of the screen and a semibold name in the chapters.

**On the web** it's one page: the title, the sentences, "Chapters" and "Action items" above the transcript, which then gets the heading "Transcript".

- The sentences are in the body style, because the larger reading style means words somebody said.
- An action item looks and works like a line of the transcript: pressing its time or its words plays the moment it was said.
- So does a chapter, which says in a few words what the talk turns to and when. There are 12 at most.
- A recording under about 15 minutes has no chapters, and neither has one that stays with one thing. There is no heading or message then.
- On iPhone, "Add to Reminders" opens the system's share sheet, without people to send it to, and there Reminders shows the words to change before anything is added. The app never asks for access to reminders. iOS only gives it to all of them.
- The first press says that the words go to Apple if Reminders sync with iCloud. After "Continue" it isn't said again.
- The reminder's link opens the recording at the second it was said and doesn't play, because a link can be pressed anywhere. If the recording isn't on this iPhone, an alert says so.
- With no summary there's no heading and no message, because most people haven't chosen a model and nothing is missing. When the model gave up, one line says so and what to check.
- Someone who has scrolled down to read keeps their place when a summary arrives above it.
- On iPhone, titles, summaries and recaps are kept like transcripts, so they can be read while the server is away, and leave with them.

### Transcript

Lines with the time they were said at the left. On iPhone the speaker's name leads each turn there, over the time. Pressing a word plays from it. Pressing a time plays from the start of its line.

- **The time is the clock's**, such as "6:15 PM", the way the iPhone writes times, because that's how people remember a conversation. Pauses the pendant skipped count. A moment has the same time everywhere: beside its line, in a summary, a recap, a search result, an answer and shared text. Only the player counts from the start, and so does everything in a recording whose date is unknown. The server says when each was said, so the two apps agree.
- **The word being spoken** gets a pale gray background and an underline in the text color. The underline carries it without color.
- **The time** is underlined on the web, always, because it can be pressed and its color hardly differs from the words beside it. On iPhone it stands small and gray in the time column, where nothing looks like a link, and pressing it plays the line.
- **A search match** gets an amber background, near-black words in both light and dark mode, and semibold type. On iPhone it ends with the word, before a comma.
- **A word that is both** keeps the match and gains the underline. This is the first thing you see after opening a search result, so neither mark may hide the other.
- The spoken mark never changes the space a word takes, so lines don't reflow during playback.
- The page follows playback until you scroll. Then it stays where you put it until you press play or a word. It also stays while you say who somebody is or correct words, even if the audio you already asked to play starts late.
- With no transcript, show "Transcript not ready" or "Could not transcribe" where the words would be. The recording can still be played.
- **"Transcribe again" is in the More menu**, because it's done once in a while. It asks first and says that the old transcript stays until the new one is ready, then which engine made it. After "Could not transcribe" it asks nothing, because nothing is replaced. The next engine is the server's setting, so the app doesn't name one.
- While a new one is made, one note at the top of the page says so, above the summary too, and one in `.primary` says when it failed and how to try again. The words stay readable and playable through both. The web has the same notes in the same place. A recording that has grown shows them too.
- When it can't be pressed, the menu says why under it: "Connect to your server first", or that one is on its way.

### Speakers

A name at the first line of each turn: on iPhone in the time column, where the eye finds a voice without reading the words, and on the web above the words. It reads "Speaker 1", "Speaker 2" until somebody gives a name.

- A line whose speaker isn't known gets "Unknown speaker", in the secondary style, so it doesn't seem to belong to the one before.
- On iPhone a long name breaks between its words, and one word that is still too long is drawn smaller. It has no chevron, because the column has no room for one. At accessibility sizes the name and the time share a line above the words.
- When no speaker is known, there's no name and no message. Nothing is missing, because the words can be read and played.
- Names that arrive while you read don't move the words you're reading.
- **Pressing "Speaker 1"** asks "Who is this?", with a name field and the people you named before. It says that the name is also used in other recordings with this voice. "Someone else spoke here" is there too, for lines that aren't this speaker's.
- **Pressing "Unknown speaker"** asks the same about those lines only.
- **Pressing a name** offers "This is me", "Change name", "Someone else spoke here" and "Remove Emma". A change of name goes for every recording, and says so.
- **"Someone else spoke here"** asks what someone else said: "Only these lines", which is chosen, or "Everything Emma says in this recording". These lines are the ones from the name to the next, and each can be unchecked. Then it asks who it was, with "Leave without a name" for when nobody knows. The web shows the lines with their checkboxes under the choice. The iPhone has them on a page behind a row that says how many, so the name field stays in reach.
- **Removing a person** asks once more, and says what goes and what stays. The way back is "Keep Emma".
- "This is me" is a checkbox. One person can have it, so beside anybody else it says who has it now. When the recording has a summary, which takes a language model, it also says that it's used for questions about what you said.
- On the web all of this unfolds under the name, and the words move down to make room. Opening another speaker closes the previous form.
- On iPhone it's a sheet at half height, so the words above it can still be read, with the system's list in it. The name field is ready to type in only while there's nobody to choose, because the keyboard covers the names. "Remove Emma" asks in an alert, whose way back iOS always shows.
- When a name can't be saved, the reason is under the field and what you typed is still in it.

### Corrections

"Correct words" stands at the end of the recording's heading, across from the way back on a narrow page. On iPhone it's the first in the More menu, because a third button in the bar would push the recording's time aside. Until "Done", pressing a word corrects it instead of playing from it. Times play as before.

- **Every line and the title get the edges of a field**, so it shows what a press does now. The words don't move when the edges appear or go. The line being spoken is still marked.
- Pressing a word opens its line with that word selected, so typing replaces it. On the web the field takes the line's place. On iPhone it's a sheet, because the keyboard would cover most lines. Return saves, and so does "Save words" or "Save title".
- **What was heard stays readable.** Under a corrected line stands "Your server heard “stimulated”" with only the words that were wrong, and "Undo". Under a title it's "Your server wrote". Without "Correct words" the page shows only the right words, because that's what somebody reads.
- After a line is saved, a second note under it offers the other lines of this recording with the same wrong word: "“stimulated” is in 14 more lines", "Correct 14 lines". Then it says what was done, with an "Undo" for all of them. It's offered once and never asked in a dialog.
- "Done" on the web saves an open field first, and no other opens meanwhile. The sheet on iPhone can't be swiped away over words that aren't saved.
- When a correction can't be saved, the reason is where it was typed, and what was typed is still there. While it's being saved, nothing more can be typed.
- **What another device saved meanwhile is shown before it's replaced.** The open field says "It now says “…”", and only "Save words" pressed after that puts the new words in its place. "Cancel" keeps the other's, and "Done" on the web isn't a yes.
- **A new transcript never closes an open field.** When its line or title isn't there any more, the field stays with what was typed and says that nothing was saved. The same goes for a recording that is gone or can't be shown. The page shows what is there now once it closes.
- **A correction that no longer fits is never dropped unsaid.** After a new transcript, "1 correction no longer fits" stands above the words and unfolds to what was heard, what it was corrected to and when, which plays, with "Remove".
- With no words, or a server that can't keep corrections, there's no "Correct words".

### Search

A field labeled "Search recordings", the number of recordings found, then results. On iPhone it's a screen of its own, with the field in the menu from iOS 26 on and in the navigation bar on iOS 18.

- On iPhone the answer is the page's band: "Found in 3 recordings", then how often a single word was said and which result comes first, "Said 6 times, best match first". A search of several words can't be counted, so then it's only "Best match first".
- A result there has its day and when it was said in the time column, then the recording's title, the words around the match and, in small, how often it was said. On the web it's the recording's day and time, the words around the match and under them when it was said. When the words you typed were not said, the words are the sentence that means about the same. Pressing it opens the recording at that moment.
- When nothing fits a search of several words, list the recordings that lack only one of them. Their count says "partial match", and a line under the words says which word is missing: "Emma" wasn't found here. A partial match must never look like an exact one.
- On the web, "Clear search" ends the label's line while there is a search, because not every browser puts a clear button in the field.
- A search with no results says how many recordings don't have a transcript yet. Otherwise "No results" would claim more than the app knows.

### Ask

A first row above the search results that leads to a page called "Answer". On the web it's "Ask", then what was typed in quotation marks. On iPhone the words are in the field beside it, so it's "Ask it as a question", in the band.

- Show it whenever the server says it can answer, for a single word too. The app can't tell a question from other words in every language. With no language model on the server, show nothing about asking.
- **Never ask before someone presses it.** An answer can take minutes, and a hosted model bills for each one. For the same reason the question goes on while another screen is open, and coming back doesn't ask it again. On the web, loading the page again shows the search for the same words, with its offer to ask.
- The question leads the page, because it scrolled away in the search field. On a wide page the search and its results stay beside the answer.
- Each part of the answer is followed by the moments it is based on: when it was said, the words and the recording. Moments are smaller than the answer, so the answer is read first. On iPhone a moment is laid out as a search result is: the day and when it was said in the time column, then the recording's title and the words.
- What the server has to say about how it looked, such as that it searched everyone's words for yours, stands between the question and the answer. It's there without an answer too, because then it can be the reason.
- **Pressing a moment plays it at once**, unlike a search result, which only opens there. Someone who presses it wants to hear whether the answer is right. On the web the way back from there is called "Answer". A moment that isn't on this iPhone says so and can't be pressed.
- Under the answer, one note says that a language model wrote it and that it can be wrong.
- When nothing was said about it, say "No answer found". When the model is off, busy or not set up, say "Can't answer" with the server's reason and "Try again". The two must never look alike: one is about your recordings and the other isn't.

### Word list

The names and other words your server should know, on a page of its own from Settings, on iPhone.

- The field and "Add word" come first, then the words in the server's order. Return adds a word and keeps the keyboard, because names come several at a time.
- Removing has a button behind Edit as well as the swipe. Edit puts the keyboard away, because it would cover the words.
- A word leaves the screen as you remove it, and comes back if the server didn't take it off.
- When the list is full, a sentence takes the field's place.
- The note under the words says where to go for an older recording, because the list alone changes no transcript. Above them it would leave no word on the first screen at the largest text sizes.
- With no server, the page says that it needs one and leads there. The row in Settings stays.

### Server page

Only on the web. It has a part each for devices, tools, storage, backups and jobs, then who changed what. Each says how things are first. Its button comes after that. When jobs or the last backup failed, or the next backup is late, a line under the page's title says so and leads there, because that part can be far down on a phone.

- A row here isn't pressed itself, so it has no chevron and doesn't change under the pointer. Its button sits at its end, and goes under the words when there's no room.
- A name and its value stand on one line, the name at the left and the value at the right in the headline type. A line with nothing but a value and no name doesn't exist.
- **Revoking asks first, in the row itself.** The question takes the row's place, says what the device can't do afterwards and what stays, and has "Revoke device", which is filled, and "Keep device". The focus goes to "Keep device", and the button that revokes isn't where the first one was, so pressing twice changes nothing. Nothing floats over the page.
- The browser somebody is using is marked "This browser" and has no "Revoke". "Sign out" does that.
- Tools such as Claude have a part of their own under the devices, because revoking a laptop doesn't stop a tool on it. They are revoked like a device, with "Revoke tool" and "Keep tool". With no tool let in, the part says so. Letting one in is a command, and one line leads to the guide.
- **The QR code appears when somebody asks for it**, dark on light in dark mode too, or many cameras can't read it. The address and the code stand beside it as text, or under it on a phone. Once the code pairs nothing any more, for whatever reason, the drawing goes and the part says that it has ended.
- A failed job says what couldn't be made, for which recording and when, with "Try again". The server's own error is behind "What went wrong".
- What a button did is said under the part's heading, and the focus goes to that heading when the button is gone. When the server doesn't answer, the part says so where the button is, and what that means: "Your server didn't answer. Kitchen iPad may still have access."
- After a failed backup the line says "Last good backup", because that's the one to count on.
- Restoring a backup isn't offered. One line says that it's a command and leads to the guide.

### Deleting

- **The trash can asks first**, in an open recording and in the bar while you pick several. The question starts with what is erased, from where and when: "this iPhone", or "this iPhone and your server". Then it says until when you can put it back, and where. Its button is red.
- At accessibility sizes a page asks instead of iOS's own question, which cuts long words off. The button comes after the words, and the page scrolls.
- An open recording closes when it is deleted, also when that happened on another device. A share that isn't given to anything yet is taken back. A reminder's link to it says "This recording was deleted", and where to put it back while that is possible: here, or on another iPhone that still has it.
- **Recently deleted** is a page in Settings, under Privacy, and its row is always there, so that people find it when they need it. Each recording has its day and time, its length and in how many days it is erased. Under them are "Put back" and "Delete now", which are words so that nobody has to guess at a gesture. Only "Delete now" asks again, and names the recording. When its days are over, a recording leaves the page by itself. If somebody presses "Put back" in that moment, the app says "Too late to put it back".
- **What still has a copy leads that page**: "Waiting for your server", "Your server can't delete yet", "Waiting for your pendant", or "Not erased yet" when something on the iPhone itself is in the way, such as a file in use. Each says what happens next. When nobody is waited for, there is nothing in its place.

### Empty and error states

A title and one or two sentences: what happened, then what still works or what to do. They start at the left edge like everything else on the page. On iPhone, use `Notice`. When the whole page has nothing to list, it stands in the band, where the page's name would be. A status has its icon before it.

- Show a button only when pressing it can help. On iPhone, "Could not transcribe" has "Try again", which replaces nothing and so asks nothing first. On the web its job is on the Server page, with the reason and "Try again".
- If something can't come along when you share several, ask before the share sheet opens. A file that is missing later is easy to overlook. An open recording already says it on its page.
- An error that blocks one thing sits where that thing would be. Only what the pendant needs from you goes to the top of the screen.
- Never show a raw error message or code on its own. Lead with a sentence from this document.

## Accessibility

These are requirements, not goals.

**Both**

- Everything works without color, without sound and without a gesture that has no button.
- A status change is announced once, not at every step of a count.

**iPhone**

- All text uses text styles, so Dynamic Type works up to the largest accessibility size. Body goes from 17 pt to 53 pt there. A recording's title stops growing at the first accessibility size in its band, because it's large already.
- At accessibility sizes, anything side by side stacks (`dynamicTypeSize.isAccessibilitySize`), and the time column goes above its words. No word may break in the middle.
- With Bold Text on, every weight of `AppType` is one heavier.
- VoiceOver reads a row as one, starting with what it is about. A to-do is one stop, with "Add to Reminders" as an action, and the turns of a transcript are headings, so the rotor goes from voice to voice.
- Targets are at least 44 by 44 pt.
- With Reduce Motion on, scrolling to the spoken word jumps instead of gliding.
- A transcript line reads as one piece of text in VoiceOver, with an action to play from it. A stop on every word would make it unreadable. While words are being corrected, a double tap opens the line and playing is a second action.

**Web**

- **Targets** are at least 44 by 44 px (`--target`). Words in a transcript, and links inside a sentence, are the exceptions. The time beside each line does the same job at full size.
- **Focus** is always visible: a 3px accent ring on `:focus-visible`. It's at least 13.55:1 against the page and the card. Speaker name fields use the ring in place of the border, so they stay the same visible height as their buttons. Everywhere else, the 2px gap keeps the ring visible around filled controls. Never remove an outline without drawing this one.
- **Focus order** follows reading order: search, the status card, recordings by day. In a recording: back, title, player, action items, transcript. A name comes before the time of its line. In an answer: back, question, moments. Don't use `tabindex` above 0.
- **Words aren't tab stops**, because an hour of talk has about 9,000 of them. Tab moves between line times, and arrow keys on the position slider make small moves.
- Opening a recording moves focus to its title. Going back returns it to the row, the moment or the link you came from. On a narrow page, bring it into view if the saved scroll position leaves it offscreen.
- Asking who a speaker is moves focus to the name field. Once the name is saved, it returns to the name above the words. A line or a title that is being corrected does the same.
- **Motion** is limited to 150ms color changes and scrolling to the spoken word. `--duration` becomes 0 under `prefers-reduced-motion`, and scrolling must check that setting too.
- Text sizes are in `rem`. Nothing scrolls sideways at 200% text size on a phone, or at 320px wide. A row's length drops under its time when there's no room beside it.
- In forced-colors mode backgrounds disappear. Filled buttons and the card carry a transparent border, which that mode draws, so they keep their shape. The row of the open recording has a transparent outline for the same reason. The underline and heavier type still mark the spoken word and the match.
