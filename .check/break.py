"""Breaks the app on purpose. Without a name it lists the breaks, with one it makes it and says which test has to notice."""
import sys
A = "App/Pendant/"
BREAKS = {
  "title-missing": ("testReadsNormallyUntilTheServerHasWrittenSomething", A + "RecordingsView.swift",
    "if let title = summaries.title(of: recording.key) { Text(title) }", ""),
  "headings-without-a-summary": ("testReadsNormallyUntilTheServerHasWrittenSomething", A + "Summaries/SummarySection.swift",
    "        if summary?.status == .failed {", "        if summary == nil { SectionTitle(\"Transcript\") }\n        if summary?.status == .failed {"),
  "opens-at-the-start": ("testAnActionItemOfADayOpensTheSecondItWasSaid", A + "RecordingView.swift", "?? start)", "?? 0)"),
  "place-lost": ("testAnActionItemOfADayOpensTheSecondItWasSaid", A + "Transcripts/TranscriptLines.swift",
    ".onChange(of: summary) { show(place, in: scroller, animated: false) }", ""),
  "words-play-from-the-start": ("testASummaryStandsAboveTheTranscriptAndPlays", A + "Summaries/SummarySection.swift",
    "play(item.startMs)", "play(0)"),
  "time-plays-from-the-start": ("testASummaryStandsAboveTheTranscriptAndPlays", A + "Summaries/SummarySection.swift",
    "startMs: item.startMs, player", "startMs: 0, player"),
  "jumps-to-the-summary": ("testASummaryThatArrivesLeavesTheWordsWhereTheyAre", A + "Transcripts/TranscriptLines.swift",
    ".onChange(of: summary) { show(place, in: scroller, animated: false) }",
    ".onChange(of: summary) { scroller.scrollTo(TranscriptLines.ID(line: 0), anchor: .top) }"),
  "silent-about-a-failure": ("testSaysWhenTheModelGaveUp", A + "Summaries/SummarySection.swift", "NotWritten(what: \"a summary\")", "EmptyView()"),
  "silent-about-a-days-failure": ("testSaysWhenTheModelGaveUp", A + "Summaries/DayRecap.swift", "NotWritten(what: \"this day's recap\")", "EmptyView()"),
}
if len(sys.argv) < 2: print("\n".join(BREAKS)); sys.exit()
test, path, old, new = BREAKS[sys.argv[1]]
text = open(path).read()
if text.count(old) != 1: sys.exit(f"{sys.argv[1]}: the code to break is not there once")
open(path, "w").write(text.replace(old, new)); print(test)
