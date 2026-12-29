import PendantKit
import ServerKit
import SwiftUI

/// The page of a recording, whose band scrolls away while its two parts stay under the bar. It keeps the line being
/// spoken in view until the person scrolls. Playing again, or pressing a word, picks it up again.
struct TranscriptScroller<Notes: View, Words: View>: View {
    let recording: Recording
    let player: RecordingPlayer
    let state: RecordingTranscript.State?
    /// It can arrive after the words.
    let summary: Summary?
    let title: String?
    let people: [String]
    /// Whether it was opened for something that was said in it.
    let opensAtWords: Bool
    let isCorrecting: Bool
    /// What is true of both parts.
    @ViewBuilder let notes: (RecordingTranscript.State?) -> Notes
    @ViewBuilder let words: (RecordingTranscript.State?) -> Words

    @Environment(\.correcting) private var correcting
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    /// Nil until the person has begun with one of the parts. Then the page never changes it by itself.
    @State private var chosen: RecordingPart?
    @State private var hasBandGone = false
    /// Under a finger, or by itself after one.
    @State private var isMoving = false
    /// Whether a part was opened while the page moved. iOS then drops the scroll to where the part begins, and lets the
    /// page come to rest where it was going.
    @State private var openedWhileMoving = false
    @State private var isFollowing = true
    /// `state`, one step later. In between, the old lines still say where they are.
    @State private var shown: RecordingTranscript.State?
    @State private var linesOnScreen = LinesOnScreen()
    /// The line somebody was reading when `shown` changed, or when they left for the summary.
    @State private var read: LinesOnScreen.Place?

    private struct Above: Equatable {
        let summary: Summary?
        let title: String?
        let people: [String]
    }

    var body: some View {
        ScrollViewReader { scroller in
            RecordingPage(title: title ?? recording.title, hasBandGone: $hasBandGone) {
                Section {
                    notes(shown)
                    switch part {
                    case .summary:
                        if let summary { SummaryPart(summary: summary, recording: recording, player: player) }
                    case .transcript:
                        if !hasParts, summary?.status == .failed { NoSummary() }
                        Color.clear.frame(height: 8)
                        words(shown)
                    }
                    Color.clear.frame(height: 24)
                } header: {
                    if hasParts {
                        RecordingTabs(part: Binding { part } set: { choose($0) })
                            .onGeometryChange(for: CGFloat.self) { $0.bottomInPage } action: { linesOnScreen.top = $0 }
                    }
                }
            } band: {
                RecordingHeader(recording: recording, title: title, people: people, hasTabs: hasParts)
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { PlayerBand(player: player) }
            .onScrollPhaseChange { _, phase in
                isMoving = phase != .idle
                if phase == .interacting {
                    isFollowing = false
                    stay()
                    openedWhileMoving = false
                }
                if !isMoving, openedWhileMoving {
                    openedWhileMoving = false
                    goToPart(in: scroller)
                }
            }
            // Words that move while somebody aims at them get another line opened, and what stands under a corrected
            // line would be gone from the screen when the sheet closes.
            .onChange(of: correcting.map { $0.opened?.id }) { _, open in
                if open != nil { isFollowing = false }
            }
            .onChange(of: isCorrecting) { if isCorrecting { choose(.transcript) } }
            .onChange(of: player.isPlaying) {
                guard player.isPlaying else { return }
                isFollowing = true
                stay()
                show(place, in: scroller)
            }
            .onChange(of: part) {
                openedWhileMoving = isMoving
                goToPart(in: scroller)
            }
            .onChange(of: place, initial: true) { old, new in
                // A place that is first shown with the page is jumped to.
                show(new, in: scroller, animated: old != new && old != nil)
            }
            // What stands above the words can come after them, and names can change how much room the lines take.
            // Neither may push away the words somebody is reading.
            .onChange(of: Above(summary: summary, title: title, people: people)) {
                guard part == .transcript else { return }
                rememberWhatIsRead()
                stayWithTheWords(in: scroller)
            }
            .onChange(of: state, initial: true) {
                if part == .transcript { rememberWhatIsRead() }
                shown = state
            }
            .onChange(of: shown) { if part == .transcript { stayWithTheWords(in: scroller) } }
            .environment(\.followsPlayback, $isFollowing)
            .environment(\.linesOnScreen, linesOnScreen)
        }
    }

    /// Whether there is more than words. Without a model on the server nothing is missing.
    private var hasParts: Bool { summary?.hasSomethingToShow == true }

    private var part: RecordingPart { hasParts ? chosen ?? (opensAtWords ? .transcript : .summary) : .transcript }

    private func choose(_ part: RecordingPart) {
        if self.part == .transcript, part != .transcript { read = transcript.flatMap(linesOnScreen.firstReadable) }
        chosen = part
    }

    /// A summary that arrives late must not take the page from somebody who reads or listens.
    private func stay() { chosen = chosen ?? part }

    private func goToPart(in scroller: ScrollViewProxy) {
        // Otherwise the band is still there, and both parts begin under it.
        if hasBandGone { scroller.scrollTo(RecordingPageContent(), anchor: .top) }
        guard part == .transcript else { return }
        if isFollowing, place != nil { show(place, in: scroller, animated: false) } else { goBackToRead(in: scroller) }
    }

    private func rememberWhatIsRead() { read = isFollowing ? nil : transcript.flatMap(linesOnScreen.firstReadable) }

    private func stayWithTheWords(in scroller: ScrollViewProxy) {
        goBackToRead(in: scroller)
        show(place, in: scroller, animated: false)
    }

    private func goBackToRead(in scroller: ScrollViewProxy) {
        if let read { scroller.scrollTo(TranscriptLines.Top(line: read.line), anchor: UnitPoint(x: 0.5, y: read.depth)) }
    }

    private var transcript: Transcript? { if case .ready(let transcript) = shown { transcript } else { nil } }

    private struct Place: Equatable {
        let line: TranscriptLines.ID
        /// How far down the line, from 0 to 1.
        var depth = 0.5
    }

    /// Nil at the very start, where the top of the page is the right place to be.
    private var place: Place? {
        guard player.milliseconds > 0, let transcript, let line = transcript.line(at: player.milliseconds) else { return nil }
        let segment = transcript.segments[line], id = TranscriptLines.ID(of: line, in: transcript)
        // At the largest sizes a long line is taller than the screen, so it is followed a row or two at a time.
        let steps = Double(segment.text.count / 20)
        guard typeSize.isAccessibilitySize, steps > 3 else { return Place(line: id) }
        let spoken = Double(player.milliseconds - segment.startMs) / Double(max(segment.endMs - segment.startMs, 1))
        return Place(line: id, depth: (min(spoken, 1) * steps).rounded() / steps)
    }

    private func show(_ place: Place?, in scroller: ScrollViewProxy, animated: Bool = true) {
        guard isFollowing, part == .transcript, let place else { return }
        withAnimation(animated && !reduceMotion ? .default : nil) {
            scroller.scrollTo(place.line, anchor: UnitPoint(x: 0.5, y: place.depth))
        }
    }
}

private extension GeometryProxy {
    /// How far down the page its lower edge is, from 0 to 1.
    var bottomInPage: CGFloat { bounds(of: .scrollView).map { (size.height - $0.minY) / $0.height } ?? 0 }
}

extension EnvironmentValues {
    /// Whether the page moves along with playback.
    @Entry fileprivate(set) var followsPlayback: Binding<Bool> = .constant(true)
    @Entry fileprivate var linesOnScreen: LinesOnScreen?
}

/// Where the lines near the screen are. Not observed, because it changes with every step of a scroll.
@MainActor private final class LinesOnScreen {
    struct Place {
        let line: TranscriptLines.ID
        /// How far down the page its words start, from 0 to 1.
        let depth: CGFloat
    }

    var depths: [TranscriptLines.ID: CGFloat] = [:]
    /// Where the names of the two parts end. Lines go on behind them.
    var top: CGFloat = 0

    /// The first line whose start can be seen. Nil at the top of the words, where the first name should be seen too.
    func firstReadable(in transcript: Transcript) -> Place? {
        guard top < 1, let (line, depth) = depths.filter({ (top..<1).contains($0.value) }).min(by: { $0.value < $1.value }),
              !transcript.segments.isEmpty, line != TranscriptLines.ID(of: 0, in: transcript) else { return nil }
        return Place(line: line, depth: depth)
    }
}

struct TranscriptLines: View {
    /// Stays with a line when others are cut where the speaker changes, unlike its place among them.
    struct ID: Hashable {
        private let startMs: Int
        /// Engines sometimes give a word no length, and then two lines can start at the same time.
        private let earlier: Int

        init(of line: Int, in transcript: Transcript) {
            let startMs = transcript.segments[line].startMs
            self.startMs = startMs
            earlier = transcript.segments[..<line].reversed().prefix { $0.startMs == startMs }.count
        }
    }

    /// Where the words of a line start.
    fileprivate struct Top: Hashable { let line: ID }

    let transcript: Transcript
    let recording: Recording
    let player: RecordingPlayer
    let matches: [SearchAnswer.Match]
    let ask: (Transcript.Speaker) -> Void

    @Environment(\.linesOnScreen) private var linesOnScreen

    private struct Line: Identifiable {
        let id: ID
        let index: Int
        let turn: Transcript.Turn?
        let endsTurn: Bool
        /// From the first word of its turn to the first of the next, in milliseconds.
        let turnTime: Range<Int>
    }

    var body: some View {
        let ids = transcript.lineIDs
        ForEach(lines) { line in
            TranscriptLine(
                segment: transcript.segments[line.index], id: ids[line.index], turn: line.turn,
                recording: recording, player: player, matches: matches, ask: ask
            )
            // Without a height, so the page can be put back to the point, however long the line has become. Inside the
            // room around it, which changes when names arrive.
            .overlay(alignment: .top) { Color.clear.frame(height: 0).id(Top(line: line.id)) }
            .onGeometryChange(for: CGFloat?.self) { line in
                line.bounds(of: .scrollView).map { -$0.minY / $0.height }
            } action: {
                linesOnScreen?.depths[line.id] = $0
            }
            // Lines of one turn stand closer together than two turns do.
            .padding(.top, line.turn == nil && transcript.namesTurns ? 4 : 13)
            .padding(.bottom, line.endsTurn ? 13 : 4)
            .padding(.horizontal, Grid.margin)
            .overlay(alignment: .leading) { PlayingEdge(player: player, time: line.turnTime) }
            .onDisappear { linesOnScreen?.depths[line.id] = nil }
        }
    }

    private var lines: [Line] {
        let segments = transcript.segments, turns = segments.indices.map(transcript.turn(startingAt:))
        // Without speakers every line stands for itself.
        let starts = segments.indices.filter { turns[$0] != nil || !transcript.namesTurns }
        return zip(starts, starts.dropFirst() + [segments.count]).flatMap { start, next in
            let end = next < segments.count ? segments[next].startMs : Int.max
            return (start..<next).map { line in
                Line(
                    id: ID(of: line, in: transcript), index: line, turn: turns[line], endsTurn: line == next - 1,
                    turnTime: segments[start].startMs..<max(end, segments[start].startMs)
                )
            }
        }
    }
}

private extension Transcript {
    /// Whether it says who speaks.
    var namesTurns: Bool { speakers?.isEmpty == false }
}

/// Marks what is playing, at the edge of the screen. Nothing before a recording has begun. Never alone: the words
/// beside it are marked too, because amber on a light page can't be seen by everybody.
struct PlayingEdge: View {
    let player: RecordingPlayer
    /// In milliseconds.
    let time: Range<Int>

    var body: some View {
        if player.isPlaying(in: time) { Color(.amber).frame(width: 6) }
    }
}

extension RecordingPlayer {
    /// Whether the audio is there, playing or stopped.
    func isPlaying(in time: Range<Int>) -> Bool { milliseconds > 0 && time.contains(milliseconds) }
}

/// The time something was said, and beside it the words. Pressing the time plays from it.
struct TimedLine<Words: View>: View {
    /// For VoiceOver, which reads the whole line as one.
    let text: String
    let startMs: Int
    let recording: Recording
    let player: RecordingPlayer
    /// Who begins to speak with it.
    var turn: Transcript.Turn?
    var ask: (Transcript.Speaker) -> Void = { _ in }
    var isBeingSpoken = false
    /// What pressing the line does for VoiceOver instead of playing it.
    var correct: (() -> Void)?
    /// Gets what plays from a time, in milliseconds.
    @ViewBuilder let words: (_ play: @escaping (Int) -> Void) -> Words

    @Environment(\.followsPlayback) private var followsPlayback

    var body: some View {
        let start = recording.time(at: startMs)
        Ledger {
            words(play)
        } lead: {
            LineLead(turn: turn, start: start, ask: ask(about:)) { play(from: startMs) }
        }
        // One stop for each line: a stop on every word would make an hour of talk unreadable.
        .accessibilityElement(children: .ignore)
        // Otherwise VoiceOver's ring takes in where a finger reaches the name and the time, and goes around the lines
        // above and below too.
        .contentShape(.accessibility, .rect)
        .accessibilityLabel(turn.map { "\($0.name), \(start), \(text)" } ?? text)
        .accessibilityValue(isBeingSpoken ? "Playing" : "")
        .accessibilityHint(correct == nil ? "Plays from \(start)" : "Corrects the words")
        // VoiceOver can go from turn to turn.
        .accessibilityAddTraits(turn == nil ? .isButton : [.isButton, .isHeader])
        .accessibilityAction { if let correct { correct() } else { play(from: startMs) } }
        .accessibilityActions {
            if correct != nil { Button("Play from \(start)") { play(from: startMs) } }
            if case .speaker(let speaker) = turn {
                Button(speaker.person == nil ? "Say who this is" : "Change who this is") { ask(about: speaker) }
            }
        }
    }

    private func play(from milliseconds: Int) {
        followsPlayback.wrappedValue = true
        player.play(fromMilliseconds: milliseconds)
    }

    private func ask(about speaker: Transcript.Speaker) {
        // The page stays while somebody says who this is, and after.
        followsPlayback.wrappedValue = false
        ask(speaker)
    }
}

/// What is said about a line, under its words.
struct UnderTimedLine<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        if typeSize.isAccessibilitySize {
            content.frame(maxWidth: .infinity, alignment: .leading)
        } else {
            Ledger { content } lead: { Color.clear.frame(height: 1) }
        }
    }
}

private struct TranscriptLine: View {
    let segment: Transcript.Segment
    let id: Transcript.LineID
    let turn: Transcript.Turn?
    let recording: Recording
    let player: RecordingPlayer
    let matches: [SearchAnswer.Match]
    let ask: (Transcript.Speaker) -> Void

    @Environment(\.correcting) private var correcting
    @Environment(\.legibilityWeight) private var weight

    var body: some View {
        let correct = correcting.map { correcting in { correcting.open(segment, id: id) } }
        VStack(alignment: .leading, spacing: 8) {
            TimedLine(
                text: segment.text, startMs: segment.startMs, recording: recording, player: player, turn: turn, ask: ask,
                isBeingSpoken: isBeingSpoken, correct: correct
            ) { play in
                Text(words)
                    .font(.said)
                    .lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
                    .opensField(correct)
                    .environment(\.openURL, OpenURLAction { link in
                        if let index = Int(link.absoluteString.dropFirst(Self.scheme.count)), segment.words.indices.contains(index) {
                            if let correcting { correcting.open(segment, id: id, at: index) } else { play(segment.words[index].startMs) }
                        }
                        return .handled
                    })
            }
            if let correcting { AboutLine(segment: segment, id: id, correcting: correcting) }
        }
    }

    private static let scheme = "word:"

    private var isBeingSpoken: Bool {
        player.milliseconds > 0 && segment.startMs <= player.milliseconds && player.milliseconds < segment.endMs
    }

    /// Each word is a link, so the text wraps, grows and reads like any other text.
    private var words: AttributedString {
        // Nothing has been spoken yet when a recording has just been opened.
        let spoken = player.isPlaying || player.milliseconds > 0 ? segment.word(at: player.milliseconds) : nil
        var line = AttributedString()
        var end = segment.text.startIndex, wasMatch = false
        let areMatches = segment.words.map(isMatch)
        for (index, range) in segment.wordRanges.enumerated() {
            guard let range else { continue }
            let isMatch = areMatches[index], goesOn = isMatch && index + 1 < areMatches.count && areMatches[index + 1], mark = AppType.saidStrong.font(weight)
            var space = AttributedString(segment.text[end..<range.lowerBound])
            if wasMatch, isMatch { space.markAsMatch(space.startIndex..<space.endIndex, in: mark) }
            line += space
            var word = AttributedString(segment.text[range])
            word.link = URL(string: "\(Self.scheme)\(index)")
            word.foregroundColor = Color(.words)
            if index == spoken {
                word.backgroundColor = Color(.spoken)
                word.underlineStyle = Text.LineStyle(pattern: .solid, color: isMatch ? Color(.onAmber) : Color(.words))
            }
            if isMatch { word.markAsMatch(goesOn ? word.startIndex..<word.endIndex : word.withoutPunctuation, in: mark) }
            line += word
            end = range.upperBound
            wasMatch = isMatch
        }
        return line + AttributedString(segment.text[end...])
    }

    private func isMatch(_ word: Transcript.Word) -> Bool {
        matches.contains { segment.isPart(word, of: $0) }
    }
}

extension AttributedString {
    /// - Parameter font: the heavier one of the words around it, so that color doesn't say it alone.
    mutating func markAsMatch(_ range: Range<Index>, in font: Font) {
        self[range].backgroundColor = Color(.amber)
        self[range].foregroundColor = Color(.onAmber)
        self[range].font = font
    }

    var withoutPunctuation: Range<Index> { withoutPunctuation(startIndex..<endIndex) }

    /// A comma after a word belongs to it in a transcript, and nobody searched for that.
    func withoutPunctuation(_ range: Range<Index>) -> Range<Index> {
        let letters = characters[range]
        guard let first = letters.firstIndex(where: { !$0.isPunctuation }),
              let last = letters.lastIndex(where: { !$0.isPunctuation }) else { return range }
        return first..<characters.index(after: last)
    }
}

extension Recording {
    /// When something was said, such as "6:15 PM", or how far into the recording if its date is unknown.
    func time(at milliseconds: Int) -> String {
        date(at: milliseconds)?.clockTime
            ?? RecordingPlayer.text(for: Double(milliseconds) / 1000, showsHours: duration >= 3600)
    }
}

extension ServerRecording {
    /// - Parameters:
    ///   - saidAt: the server's time for it, which counts when the recording isn't on this iPhone.
    ///   - recording: the same one on this iPhone, if it is there.
    func date(at milliseconds: Int, saidAt: Date?, in recording: Recording?) -> Date? {
        recording.map { $0.date(at: milliseconds) } ?? date(at: milliseconds, saidAt: saidAt)
    }

    /// The same as a time of day, or how far into the recording if its date is unknown.
    func time(at milliseconds: Int, saidAt: Date?, in recording: Recording?) -> String {
        if let recording { return recording.time(at: milliseconds) }
        return date(at: milliseconds, saidAt: saidAt)?.clockTime
            ?? RecordingPlayer.text(for: Double(milliseconds) / 1000, showsHours: durationMs >= 3_600_000)
    }
}

extension RecordingPlayer {
    /// How far into a recording, with hours only when the recording is that long.
    nonisolated static func text(for seconds: TimeInterval, showsHours: Bool) -> String {
        // Rounded down, as a clock does: a line at 0:08.7 starts at 0:08.
        Duration.seconds(seconds).formatted(.time(pattern: showsHours
            ? .hourMinuteSecond(padHourToLength: 1, fractionalSecondsLength: 0, roundFractionalSeconds: .down)
            : .minuteSecond(padMinuteToLength: 1, fractionalSecondsLength: 0, roundFractionalSeconds: .down)))
    }
}
