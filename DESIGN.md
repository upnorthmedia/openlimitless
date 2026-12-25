# Design

One design for the iPhone app and the web app. Each rule here comes with its reason, so you can tell when it stops applying.

- `design/tokens.css` holds the web's colors, type, spacing, radii and focus ring.
- `design/specimen.html` draws every token and component. Open it in a browser, no build needed.
- The iPhone app uses neither file. It uses Apple's own components, colors and text styles, and this document says which.

The product's name, logo and icon are not decided here. Nothing below depends on them.

## What it should feel like

You wear a pendant all day and it holds private conversations. The app has one job: tell you plainly that your recordings are safe, and find a moment when you need it. So:

- **State before decoration.** The first thing on screen is what's happening and whether you need to do anything.
- **Quiet when all is well.** Nothing celebrates. "Backed up" is plain text and a gray check.
- **It looks like the device it's on.** On iPhone that means Apple's components. On the web it means the reader's system font, plain rows and one kind of filled card.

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

"Page" is how the pendant stores audio. It never appears on screen.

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
- If everything is already confirmed and the server goes away, keep "Backed up" and its time. It's still true.
- "Server not reachable" is about the server, so it appears once per screen. The recordings say "Waiting to back up".
- With no server set up, show none of these, and no search field.

## Color

Color carries four meanings: press this, live, act now, and here in the text. Everything else is gray.

- **Blue** is anything you can press, plus the focus ring and progress. On iPhone it's the system's own blue. The web's is darker, so it can be read on white. No brand color has been chosen, and this isn't one. Rows and search results can be pressed too, but they show it with a chevron, so a long list isn't a wall of blue.
- **Green means a live connection right now, and nothing else.** If a finished backup were green too, a glance at the screen couldn't tell you whether the pendant is connected.
- **Red means act now or lose something**: the pendant is about to stop recording, or recordings can't be saved. A problem that costs you nothing yet gets a plain triangle and, if you can fix it, a button. "Server not reachable" isn't red, because the recordings are still on the phone and the app keeps trying.
- **Pale blue and yellow** sit behind words in a transcript: blue for the word being spoken, yellow for a search match.
- Color is never the only sign. Green comes with "Connected", red with a sentence, and both highlights with a second mark.

### Web

Roles are in `design/tokens.css`. Each has a light and a dark value and follows the system setting.

Contrast is measured with the WCAG 2.2 formula and rounded down. Text needs 4.5:1. Icons, control edges and the focus ring need 3:1. The specimen recomputes these from the tokens, so if the two disagree, this table is out of date.

| Color | Background | Light | Dark | Needs |
| --- | --- | --- | --- | --- |
| `text` | `bg` | 17.18 | 16.74 | 4.5 |
| `text` | `surface` | 15.50 | 15.04 | 4.5 |
| `text` | `spoken` | 13.78 | 10.37 | 4.5 |
| `text` | `match` | 13.76 | 7.71 | 4.5 |
| `text-secondary` | `bg` | 6.84 | 8.02 | 4.5 |
| `text-secondary` | `surface` | 6.17 | 7.21 | 4.5 |
| `accent` | `bg` | 5.80 | 8.41 | 4.5 |
| `accent` | `surface` | 5.23 | 7.56 | 4.5 |
| `accent` | `fill` | 4.66 | 6.07 | 4.5 |
| `on-accent` | `accent` | 5.80 | 7.80 | 4.5 |
| `live` | `surface` | 4.88 | 8.06 | 3 |
| `danger` | `bg` | 5.97 | 7.61 | 4.5 |
| `danger` | `surface` | 5.38 | 6.84 | 4.5 |
| `border` | `bg` | 3.66 | 4.52 | 3 |

- `line` is only 1.40 on `bg` in light and 1.55 in dark, on purpose. It only separates rows that spacing already separates. Never use it as the edge of a control.
- Use only the pairs above. A new pair goes in this table and in the specimen first.
- Web blue, green and red are darker in light mode than Apple's, which don't reach 4.5:1 on white.

### iPhone

Use semantic system colors and no hex values, so dark mode, Increase Contrast and future iOS versions work without us.

| Role | SwiftUI |
| --- | --- |
| Words | `.primary` |
| Details | `.secondary` |
| Things you can press | the default tint |
| Live connection | `.green`, on the icon |
| Act now | `.red`, on the icon |
| Word being spoken | tint at 20% behind `.primary` text, with a `.primary` underline |
| Search match | `.yellow` at 35% behind `.primary` text, semibold |
| Both at once | the search match, plus the underline |

Measured on iOS 26.5. "Contrast on" is the Increase Contrast setting. The light background is white, and the dark one is a list cell.

| Color | Light | Dark | Light, contrast on | Dark, contrast on |
| --- | --- | --- | --- | --- |
| `.primary` | 21.00 | 17.01 | 21.00 | 15.49 |
| `.secondary` | 3.44 | 5.95 | 5.97 | 7.10 |
| tint (blue) | 3.52 | 5.26 | 4.57 | 7.20 |
| white on the tint | 3.52 | 3.23 | 4.57 | 2.15 |
| `.green` | 2.22 | 8.42 | 4.54 | 8.42 |
| `.red` | 3.57 | 4.96 | 4.56 | 5.28 |
| `.primary` on the spoken word | 16.46 | 12.99 | 16.03 | 10.44 |
| `.primary` on a search match | 17.93 | 6.54 | 13.19 | 5.81 |

Apple's colors miss 4.5:1 in several places. What we do about it:

- **Red and green go on the icon, and the words beside them stay `.primary`.** Small red text on white is 3.57:1, on the one message you must not miss.
- **The green icon is 2.22:1 on white, so it never stands alone.** The word "Connected" beside it carries the meaning.
- **`.secondary` never holds the only copy of something you need to act on.** It's fine for details, and Increase Contrast lifts it to 5.97:1.
- **Buttons keep Apple's colors.** Matching every other app on the phone is worth more here than a private blue. Use the system's button styles and don't draw your own: white text on the raw tint can drop to 2.15:1.

## Type

Both apps use the system font. No font earns its download here: the screens are times, short statuses and long transcripts, which system fonts are drawn for. It also covers every language a transcript may be in, never shifts the page while loading and needs no license.

**On iPhone** that's SF through Apple's text styles. Never set a size in points for text. The one fixed size in the app is the 64 pt play symbol, which is a control and not text.

**On the web** it's the reader's own system font: SF on Apple devices, Segoe UI on Windows, Roboto on Android, with Noto Sans, Helvetica Neue and Arial behind them. The list names fonts instead of using `system-ui`, which on some Windows languages picks a font drawn for a different script. Apple doesn't license SF as a web font, so never bundle it.

| Role | Web token | Web | iPhone style | Use |
| --- | --- | --- | --- | --- |
| Title | `--type-title` | 28px semibold | `.largeTitle`, from the navigation bar | the page |
| Section | `--type-section` | 20px semibold | the list's section header | days, messages |
| Headline | `--type-headline` | 16px semibold | `.headline` | card titles, row times, buttons |
| Body | `--type-body` | 16px | `.body` | everything else |
| Reading | `--type-reading` | 18px, 1.65 line height | `.body` with extra line spacing | transcripts |
| Secondary | `--type-secondary` | 14px | `.subheadline` | details |
| Small | `--type-small` | 13px | `.footnote` | notes beside a control |
| Code | `--type-code` | 16px monospaced | `.body.monospaced()` | pairing codes, server addresses |

- **Two weights, regular and semibold.** More would ask the reader to rank things the layout already ranks.
- **No letter spacing changes.** SF and Segoe UI Variable already adjust spacing by size, and tightening small text makes it harder to read.
- **No all-caps labels.** They're slower to read, and a heading that needs a second heading above it needs rewriting.
- **Digits line up.** Use `.monospacedDigit()` or `tabular-nums` for times, lengths and counts, so a running clock doesn't jitter.
- Transcripts stop at `--measure`, 65 characters. Longer lines make it easy to lose your place.
- Nothing is smaller than 13px on the web.

## Spacing, shape and layout

Web spacing is 4, 8, 12, 16, 24, 40 and 64 px, as `--space-1` to `--space-7`. The iPhone app already uses 4, 12, 24 and 40 pt, and otherwise the system's own padding. The steps widen as they grow, so a gap inside a group never looks like a gap between groups.

- 4 and 8 inside a line or a pair, 12 and 16 inside a component, 24 between components, 40 and 64 between parts of a page.
- Radii: 3px behind a word, 8px on controls, 12px on the card, fully round for player buttons and progress. iPhone shapes come from the system.
- **No shadows and no gradients.** Nothing floats, so nothing needs to look like it does.
- **One kind of filled card**, for status. Recordings, results and messages sit on the page, split by space and hairlines. If every row were a card, status would stop standing out.
- On a phone-width page everything is one column. From 64rem wide, the web app may put the list beside the open recording. Below that, they're separate pages.

## Icons

- **iPhone:** SF Symbols.
- **Web:** [Lucide](https://lucide.dev), under the ISC license. Apple's terms keep SF Symbols to apps on its own platforms. Copy the icons in, don't load them from another site, and keep the license notice with them.
- An icon supports words. It stands alone only in the player and as the check on a backed-up row, and there it has a spoken label.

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
| Opens a recording | drawn by `NavigationLink` | `chevron-right` |
| Search | `magnifyingglass` | `search` |
| Play, pause | `play.circle.fill`, `pause.circle.fill` | `play`, `pause` on a filled circle |
| Skip 15 seconds | `gobackward.15`, `goforward.15` | `rotate-ccw`, `rotate-cw` with "15" inside |

## Components

On iPhone, start from the system component: `List`, `NavigationStack`, `Label`, `ProgressView`, `ContentUnavailableView`, `.searchable`. They bring Dynamic Type, VoiceOver and new iOS looks for free. On the web, start from the matching HTML element.

### Status card

An icon and a title, one line of detail, progress if something is running, then at most one button.

- The title says the state in a few words. The detail says why, or what to do.
- The button is filled when nothing else can happen until you press it, such as "Connect pendant", or when waiting could cost you audio, such as "Sync now" on a nearly full pendant. Otherwise "Sync now" is quiet, and so is "Stop looking".
- Battery sits at the end of the title line. It turns red at 15% or less when it isn't charging.
- Storage over 80% adds "It stops recording when it's full." in the act-now style.
- The web app has no Bluetooth link to the pendant. It uses the same card for your server and your phones.

### Recording row

Start time, length, backup state. The whole row opens the recording, and a chevron at the end says so. Rows are grouped by day: Today, Yesterday, then the full date.

- The time is the title, because it's how people remember a conversation.
- A backed-up recording gets a gray check, with "Backed up" as its spoken label. Any other state is spelled out under the time, with its icon: "Waiting to back up", "Backing up". Those mean the only copy is still on the phone, and a clock beside "2 min, 56 sec" would read as part of the length.
- An encrypted recording says "Encrypted" with a lock where the length would be.
- With no server set up, there's no backup state.
- On the web, rows stop at `--measure`, so the length stays near the time it belongs to.

### Player

Position, elapsed and total time, then back 15 seconds, play or pause, forward 15 seconds. On a wide page the buttons and the position share a line.

- Play is the one filled control, and the largest.
- On the web, the position is a native range input that announces the time ("0:48"), not a number.
- It stays in view while a long transcript scrolls under it.

### Transcript

Lines with a start time at the left. Pressing a word plays from it. Pressing a time plays from the start of its line.

- **The word being spoken** gets a pale blue background and an underline in the text color. The underline carries it without color. It isn't blue, because a blue underline looks like a link.
- **A search match** gets a yellow background and semibold type.
- **A word that is both** keeps the match and gains the underline. This is the first thing you see after opening a search result, so neither mark may hide the other.
- The spoken mark never changes the space a word takes, so lines don't reflow during playback.
- The page follows playback until you scroll. Then it stays where you put it until you press play or a word.
- With no transcript, show "Transcript not ready" or "Could not transcribe" where the words would be, with the player still above.

### Search

A field labeled "Search recordings", the number of recordings found, then results. On iPhone, use `.searchable`.

- A result is the recording's day and time, the words around the match, and where in the recording it is. Pressing it opens the recording at that moment.
- A search with no results says how many recordings don't have a transcript yet. Otherwise "No results" would claim more than the app knows.

### Empty and error states

An icon, a title and one or two sentences: what happened, then what still works or what to do. On iPhone, use `ContentUnavailableView`, which centers them. On the web they start at the left edge like everything else on the page.

- Show a button only when pressing it can help. "Could not transcribe" has none until the server can try again.
- An error that blocks one thing sits where that thing would be. Only "act now" problems go to the top of the screen.
- Never show a raw error message or code on its own. Lead with a sentence from this document.

## Accessibility

These are requirements, not goals.

**Both**

- Everything works without color, without sound and without a gesture that has no button.
- A status change is announced once, not at every step of a count.

**iPhone**

- All text uses text styles, so Dynamic Type works up to the largest accessibility size. Body goes from 17 pt to 53 pt there.
- At accessibility sizes, anything side by side stacks (`dynamicTypeSize.isAccessibilitySize`). No word may break in the middle.
- Targets are at least 44 by 44 pt.
- With Reduce Motion on, scrolling to the spoken word jumps instead of gliding.
- A transcript line reads as one piece of text in VoiceOver, with an action to play from it. A stop on every word would make it unreadable.

**Web**

- **Targets** are at least 44 by 44 px (`--target`). Words in a transcript, and links inside a sentence, are the exceptions. The time beside each line does the same job at full size.
- **Focus** is always visible: a 3px accent ring with a 2px gap (`--focus-ring`, `--focus-offset`), on `:focus-visible`. It's at least 5.23:1 against the page and the card. The gap keeps it visible around a filled blue button. Never remove an outline without drawing this one.
- **Focus order** follows reading order: search, status card, recordings by day. In a recording: back, title, player, transcript. Don't use `tabindex` above 0.
- **Words aren't tab stops**, because an hour of talk has about 9,000 of them. Tab moves between line times, and arrow keys on the position slider make small moves.
- Opening a recording moves focus to its title. Going back returns it to the row you came from.
- **Motion** is limited to 150ms color changes and scrolling to the spoken word. `--duration` becomes 0 under `prefers-reduced-motion`, and scrolling must check that setting too.
- Text sizes are in `rem`. Nothing scrolls sideways at 200% text size on a phone, or at 320px wide. A row's length drops under its time when there's no room beside it.
- In forced-colors mode backgrounds disappear. Filled buttons carry a transparent border, which that mode draws, so they keep their shape. The underline and heavier type still mark the spoken word and the match.

## Where the iPhone app falls short today

Found while writing this, on iOS 26.5. Fix each one when you next touch its view, then remove it here.

- `PendantCard` at the largest text size breaks "Connected" into "Con-nect-ed" and splits "82%" across two lines. The title line should stack.
- `PendantCard` and `HomeView` set small text in red on white, at 3.57:1. The icon should be red and the words `.primary`.
- "Could not save recordings" is followed by the database's own error text. It should say what to do.
- "Sync now" stays quiet when the pendant is over 80% full. It should be the filled button then.
