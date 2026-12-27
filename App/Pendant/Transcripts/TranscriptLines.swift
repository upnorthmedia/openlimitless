import PendantKit
import ServerKit
import SwiftUI

/// Scrolls the words under the floating player, and keeps the line being spoken in view until the person
/// scrolls. Playing again, or pressing a word, picks it up again.
struct TranscriptScroller<Content: View, Controls: View>: View {
    let player: RecordingPlayer
    let transcript: Transcript?
    /// What stands above the words. It can arrive after them.
    let summary: Summary?
    @ViewBuilder let content: Content
    @ViewBuilder let controls: Controls

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var isFollowing = true

    var body: some View {
        ScrollViewReader { scroller in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) { content }
                    .padding()
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { controls.floatingPlayer() }
            .keepsTitleReadable()
            .onScrollPhaseChange { _, phase in
                if phase == .interacting { isFollowing = false }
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
            .environment(\.followsPlayback, $isFollowing)
        }
    }

    private struct Place: Equatable {
        let line: Int
        /// How far down the line, from 0 to 1.
        var depth = 0.5
    }

    /// Nil at the very start, where the top of the page is the right place to be.
    private var place: Place? {
        guard player.milliseconds > 0, let transcript, let line = transcript.line(at: player.milliseconds) else { return nil }
        let segment = transcript.segments[line]
        // At the largest sizes a long line is taller than the screen, so it is followed a row or two at a time.
        let steps = Double(segment.text.count / 20)
        guard typeSize.isAccessibilitySize, steps > 3 else { return Place(line: line) }
        let spoken = Double(player.milliseconds - segment.startMs) / Double(max(segment.endMs - segment.startMs, 1))
        return Place(line: line, depth: (min(spoken, 1) * steps).rounded() / steps)
    }

    private func show(_ place: Place?, in scroller: ScrollViewProxy, animated: Bool = true) {
        guard isFollowing, let place else { return }
        withAnimation(animated && !reduceMotion ? .default : nil) {
            scroller.scrollTo(TranscriptLines.ID(line: place.line), anchor: UnitPoint(x: 0.5, y: place.depth))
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
}

struct TranscriptLines: View {
    struct ID: Hashable { let line: Int }

    let transcript: Transcript
    let recording: Recording
    let player: RecordingPlayer
    let matches: [SearchAnswer.Match]

    var body: some View {
        ForEach(transcript.segments.indices, id: \.self) { index in
            TranscriptLine(segment: transcript.segments[index], recording: recording, player: player, matches: matches).id(ID(line: index))
        }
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
                // As wide as the widest time, so every line starts at the same place.
                Text(recording.widestTime).hidden()
                    .overlay(alignment: .leading) { Text(start).underline().fixedSize() }
                    .font(.subheadline)
                    .monospacedDigit()
                    .frame(minWidth: 44, minHeight: 44, alignment: .leading)
                    .contentShape(.rect)
            }
            .buttonStyle(.borderless)
            words(play).frame(maxWidth: .infinity, alignment: .leading)
        }
        // One stop for each line: a stop on every word would make an hour of talk unreadable.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(text)
        .accessibilityHint("Plays from \(start)")
        .accessibilityAddTraits(isBeingSpoken ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction { play(from: startMs) }
    }

    private func play(from milliseconds: Int) {
        followsPlayback.wrappedValue = true
        player.play(fromMilliseconds: milliseconds)
    }
}

private struct TranscriptLine: View {
    let segment: Transcript.Segment
    let recording: Recording
    let player: RecordingPlayer
    let matches: [SearchAnswer.Match]

    var body: some View {
        TimedLine(text: segment.text, startMs: segment.startMs, recording: recording, player: player, isBeingSpoken: isBeingSpoken) { play in
            Text(words)
                .lineSpacing(6)
                .environment(\.openURL, OpenURLAction { link in
                    if let index = Int(link.absoluteString.dropFirst(Self.scheme.count)), segment.words.indices.contains(index) {
                        play(segment.words[index].startMs)
                    }
                    return .handled
                })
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
    /// - Parameter recording: the same one on this iPhone, if it is there. Without its pages nothing says how
    ///   long the pauses were that the pendant skipped, so the time is then too early by those before it.
    func time(at milliseconds: Int, in recording: Recording?) -> String {
        if let recording { return recording.time(at: milliseconds) }
        let seconds = Double(milliseconds) / 1000
        return startedAt?.addingTimeInterval(seconds).formatted(date: .omitted, time: .shortened)
            ?? RecordingPlayer.text(for: seconds, showsHours: durationMs >= 3_600_000)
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
