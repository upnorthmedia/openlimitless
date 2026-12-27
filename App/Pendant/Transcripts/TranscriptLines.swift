import PendantKit
import ServerKit
import SwiftUI

/// Scrolls the words under the floating player, and keeps the line being spoken in view until the person
/// scrolls. Playing again, or pressing a word, picks it up again.
struct TranscriptScroller<Content: View, Controls: View>: View {
    let player: RecordingPlayer
    let state: RecordingTranscript.State?
    /// What stands above the words. It can arrive after them.
    let summary: Summary?
    @ViewBuilder let content: (RecordingTranscript.State?) -> Content
    @ViewBuilder let controls: Controls

    @Environment(\.correcting) private var correcting
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var isFollowing = true
    /// `state`, one step later. In between, the old lines still say where they are.
    @State private var shown: RecordingTranscript.State?
    @State private var linesOnScreen = LinesOnScreen()
    /// The line somebody was reading when `shown` changed.
    @State private var read: LinesOnScreen.Place?

    var body: some View {
        ScrollViewReader { scroller in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) { content(shown) }
                    .padding()
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { controls.floatingPlayer() }
            .keepsTitleReadable()
            .onScrollPhaseChange { _, phase in
                if phase == .interacting { isFollowing = false }
            }
            // Words that move while somebody aims at them get another line opened, and what stands under a corrected
            // line would be gone from the screen when the sheet closes.
            .onChange(of: correcting.map { $0.opened?.id }) { _, open in
                if open != nil { isFollowing = false }
            }
            .onChange(of: player.isPlaying) {
                guard player.isPlaying else { return }
                isFollowing = true
                show(place, in: scroller)
            }
            .onChange(of: place, initial: true) { old, new in
                // A place that is first shown with the page is jumped to.
                show(new, in: scroller, animated: old != new && old != nil)
            }
            .onChange(of: summary) { show(place, in: scroller, animated: false) }
            .onChange(of: state, initial: true) {
                read = isFollowing ? nil : transcript.flatMap(linesOnScreen.firstReadable)
                shown = state
            }
            .onChange(of: shown) {
                // Names take up room between the lines, and must not push away the words somebody is reading.
                if let read { scroller.scrollTo(TranscriptLines.Top(line: read.line), anchor: UnitPoint(x: 0.5, y: read.depth)) }
                show(place, in: scroller, animated: false)
            }
            .environment(\.followsPlayback, $isFollowing)
            .environment(\.linesOnScreen, linesOnScreen)
        }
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
        guard isFollowing, let place else { return }
        withAnimation(animated && !reduceMotion ? .default : nil) {
            scroller.scrollTo(place.line, anchor: UnitPoint(x: 0.5, y: place.depth))
        }
    }
}

private extension View {
    /// Words scroll up behind the title and the clock, and iOS 26's usual soft edge leaves all of them unreadable.
    @ViewBuilder func keepsTitleReadable() -> some View {
        if #available(iOS 26, *) { scrollEdgeEffectStyle(.hard, for: .top) } else { self }
    }

    /// Glass over the words on iOS 26, and the material of the system's bars before it.
    @ViewBuilder func floatingPlayer() -> some View {
        if #available(iOS 26, *) {
            padding(.horizontal, 20).padding(.vertical, 14).glassEffect(.regular, in: .rect(cornerRadius: 32)).padding(.horizontal)
        } else {
            padding().background(.bar)
        }
    }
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

    /// The first line whose start can be seen. Nil at the top of the words, where the first name should be seen too.
    func firstReadable(in transcript: Transcript) -> Place? {
        guard let (line, depth) = depths.filter({ 0..<1 ~= $0.value }).min(by: { $0.value < $1.value }),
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
    }

    var body: some View {
        let ids = transcript.lineIDs
        ForEach(transcript.segments.indices.map { Line(id: ID(of: $0, in: transcript), index: $0) }) { line in
            VStack(alignment: .leading, spacing: 0) {
                if let turn = transcript.turn(startingAt: line.index) { SpeakerName(turn: turn, recording: recording, ask: ask) }
                TranscriptLine(
                    segment: transcript.segments[line.index], id: ids[line.index],
                    recording: recording, player: player, matches: matches
                )
                // Without a height, so the page can be put back to the point, however long the line has become.
                .overlay(alignment: .top) { Color.clear.frame(height: 0).id(Top(line: line.id)) }
                .onGeometryChange(for: CGFloat?.self) { line in
                    line.bounds(of: .scrollView).map { -$0.minY / $0.height }
                } action: {
                    linesOnScreen?.depths[line.id] = $0
                }
                .onDisappear { linesOnScreen?.depths[line.id] = nil }
            }
        }
    }
}

/// Keeps room for the widest time, so that every line starts at the same place, and a name where the words do.
struct TimeColumn: View {
    let recording: Recording

    var body: some View {
        Text(recording.widestTime).hidden()
            .font(.subheadline)
            .monospacedDigit()
            .frame(minWidth: 44, alignment: .leading)
    }
}

/// The time something was said, and beside it the words. Pressing the time plays from it.
struct TimedLine<Words: View>: View {
    /// For VoiceOver, which reads the whole line as one.
    let text: String
    let startMs: Int
    let recording: Recording
    let player: RecordingPlayer
    var isBeingSpoken = false
    /// What pressing the line does for VoiceOver instead of playing it.
    var correct: (() -> Void)?
    /// Gets what plays from a time, in milliseconds.
    @ViewBuilder let words: (_ play: @escaping (Int) -> Void) -> Words

    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.followsPlayback) private var followsPlayback

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        let start = recording.time(at: startMs)
        layout {
            Button { play(from: startMs) } label: {
                TimeColumn(recording: recording)
                    .overlay(alignment: .leading) { Text(start).font(.subheadline).monospacedDigit().underline().fixedSize() }
                    .frame(minHeight: 44)
                    .contentShape(.rect)
            }
            .buttonStyle(.borderless)
            words(play).frame(maxWidth: .infinity, alignment: .leading)
        }
        // One stop for each line: a stop on every word would make an hour of talk unreadable.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(text)
        .accessibilityHint(correct == nil ? "Plays from \(start)" : "Corrects the words")
        .accessibilityAddTraits(isBeingSpoken ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction { if let correct { correct() } else { play(from: startMs) } }
        .accessibilityActions {
            if correct != nil { Button("Play from \(start)") { play(from: startMs) } }
        }
    }

    private func play(from milliseconds: Int) {
        followsPlayback.wrappedValue = true
        player.play(fromMilliseconds: milliseconds)
    }
}

/// What is said about a line, under its words.
struct UnderTimedLine<Content: View>: View {
    let recording: Recording
    @ViewBuilder let content: Content

    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            if !typeSize.isAccessibilitySize { TimeColumn(recording: recording).accessibilityHidden(true) }
            content.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

private struct TranscriptLine: View {
    let segment: Transcript.Segment
    let id: Transcript.LineID
    let recording: Recording
    let player: RecordingPlayer
    let matches: [SearchAnswer.Match]

    @Environment(\.correcting) private var correcting

    var body: some View {
        let correct = correcting.map { correcting in { correcting.open(segment, id: id) } }
        VStack(alignment: .leading, spacing: 8) {
            TimedLine(
                text: segment.text, startMs: segment.startMs, recording: recording, player: player,
                isBeingSpoken: isBeingSpoken, correct: correct
            ) { play in
                Text(words)
                    .lineSpacing(6)
                    .opensField(correct)
                    .environment(\.openURL, OpenURLAction { link in
                        if let index = Int(link.absoluteString.dropFirst(Self.scheme.count)), segment.words.indices.contains(index) {
                            if let correcting { correcting.open(segment, id: id, at: index) } else { play(segment.words[index].startMs) }
                        }
                        return .handled
                    })
            }
            if let correcting { AboutLine(segment: segment, id: id, correcting: correcting, recording: recording) }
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
        var end = segment.text.startIndex
        for (index, range) in segment.wordRanges.enumerated() {
            guard let range else { continue }
            line += AttributedString(segment.text[end..<range.lowerBound])
            var word = AttributedString(segment.text[range])
            word.link = URL(string: "\(Self.scheme)\(index)")
            word.foregroundColor = .primary
            let isMatch = isMatch(segment.words[index])
            if index == spoken {
                word.backgroundColor = Color(.spoken)
                word.underlineStyle = Text.LineStyle(pattern: .solid, color: isMatch ? Color(.onMatch) : .primary)
            }
            if isMatch { word.markAsMatch() }
            line += word
            end = range.upperBound
        }
        return line + AttributedString(segment.text[end...])
    }

    private func isMatch(_ word: Transcript.Word) -> Bool {
        matches.contains { segment.isPart(word, of: $0) }
    }
}

extension AttributedStringProtocol {
    mutating func markAsMatch() {
        self.backgroundColor = Color(.match)
        // Not .primary, which is white in dark mode and can't be read on amber.
        self.foregroundColor = Color(.onMatch)
        self.font = Font.body.weight(.semibold)
    }
}

extension Recording {
    /// When something was said, such as "6:15 PM", or how far into the recording if its date is unknown.
    func time(at milliseconds: Int) -> String {
        date(at: milliseconds)?.formatted(date: .omitted, time: .shortened)
            ?? RecordingPlayer.text(for: Double(milliseconds) / 1000, showsHours: duration >= 3600)
    }

    /// With two digits for the hour, which a recording can reach half way.
    fileprivate var widestTime: String {
        guard startedAt != nil else { return time(at: Int(duration * 1000)) }
        return Date(timeIntervalSince1970: 22 * 3600).formatted(Date.FormatStyle(date: .omitted, time: .shortened, timeZone: .gmt))
    }
}

extension ServerRecording {
    /// - Parameters:
    ///   - saidAt: the server's time for it, which counts when the recording isn't on this iPhone.
    ///   - recording: the same one on this iPhone, if it is there.
    func time(at milliseconds: Int, saidAt: Date?, in recording: Recording?) -> String {
        if let recording { return recording.time(at: milliseconds) }
        return date(at: milliseconds, saidAt: saidAt)?.formatted(date: .omitted, time: .shortened)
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
