import PendantKit
import ServerKit
import SwiftUI

extension Summary {
    /// False for a title alone, which the page's band shows, and when none was written.
    var hasSomethingToShow: Bool {
        summary != nil || !actionItems.isEmpty || chapters?.isEmpty == false
    }
}

/// What a recording is about, what is left to do and what was talked about when.
struct SummaryPart: View {
    let summary: Summary
    let recording: Recording
    let player: RecordingPlayer

    @Environment(\.followsPlayback) private var followsPlayback

    var body: some View {
        if summary.status == .failed { NoSummary() }
        if let text = summary.summary {
            Text(text).lineSpacing(4).fixedSize(horizontal: false, vertical: true).padding(.horizontal, Grid.margin).padding(.top, 20)
        }
        Color.clear.frame(height: 22)
        if !summary.actionItems.isEmpty {
            ToDoBand(toDos: toDos) { play(from: $0.milliseconds) }
        }
        if let chapters = summary.chapters, !chapters.isEmpty {
            Text("Chapters")
                .font(.section)
                .padding(.horizontal, Grid.margin)
                .padding(.top, summary.actionItems.isEmpty ? 0 : 24)
                .padding(.bottom, 6)
                .accessibilityAddTraits(.isHeader)
            ForEach(chapters.indices, id: \.self) { index in
                let end = index + 1 < chapters.count ? chapters[index + 1].startMs : Int.max
                ChapterRow(
                    title: chapters[index].title, start: recording.time(at: chapters[index].startMs),
                    isPlaying: player.isPlaying(in: chapters[index].startMs..<max(end, chapters[index].startMs))
                ) { play(from: chapters[index].startMs) }
                    .overlay(alignment: .top) { if index > 0 { Hairline().padding(.leading, Grid.margin) } }
            }
        }
    }

    /// The newest first, as on the day's own list.
    private var toDos: [ToDo] {
        summary.actionItems.sorted { $0.startMs > $1.startMs }.map { ToDo($0, in: recording) }
    }

    private func play(from milliseconds: Int) {
        followsPlayback.wrappedValue = true
        player.play(fromMilliseconds: milliseconds)
    }
}

/// Says so above what an earlier try left, or above the words when there is nothing.
struct NoSummary: View {
    var body: some View { NotWritten(what: "a summary").padding(.horizontal, Grid.margin).padding(.top, 20) }
}

/// When a part of the talk began, and what it is about. Pressing it plays from there.
private struct ChapterRow: View {
    let title: String
    let start: String
    let isPlaying: Bool
    let play: () -> Void

    var body: some View {
        Button(action: play) {
            Ledger {
                Text(title).font(isPlaying ? .rowTitle : .words).fixedSize(horizontal: false, vertical: true)
            } lead: {
                Text(start.whole)
                    .font(isPlaying ? .detailStrong : .detail)
                    .foregroundStyle(isPlaying ? .primary : .secondary)
                    .monospacedDigit()
            }
            .padding(.vertical, 11)
            .padding(.horizontal, Grid.margin)
            .frame(minHeight: 44)
            .overlay(alignment: .leading) { if isPlaying { Color(.amber).frame(width: 6) } }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .accessibilityValue(isPlaying ? "Playing" : "")
        .accessibilityHint("Plays from \(start)")
    }
}
