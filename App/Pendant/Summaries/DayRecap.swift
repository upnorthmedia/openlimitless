import PendantKit
import ServerKit
import SwiftUI

/// What happened on a day, as rows above its recordings. What's left to do is folded, because a full
/// day can have dozens and the recordings come after it.
struct DayRecap: View {
    let recap: Recap
    /// Those on this iPhone.
    let recordings: [Recording]
    @Binding var isOpen: Bool

    var body: some View {
        let items = recap.newestFirst
        Group {
            if recap.status == .failed {
                NotWritten(what: "this day's recap")
            } else if let text = recap.text {
                Text(text)
            }
        }
        // The text and its action items are one thing. Another day's recap can follow them.
        .listRowSeparator(items.isEmpty ? .automatic : .hidden, edges: .bottom)
        if !items.isEmpty {
            let onThisIPhone = Dictionary(recordings.map { ($0.key, $0) }) { first, _ in first }
            let times = items.map { recording, item in recording.time(at: item.startMs, in: onThisIPhone[recording.key]) }
            let widest = times.max { $0.count < $1.count } ?? ""
            DisclosureGroup(isExpanded: $isOpen) {
                ForEach(items.indices, id: \.self) { index in
                    let row = ActionItemRow(text: items[index].item.text, time: times[index], widestTime: widest)
                    if let recording = onThisIPhone[items[index].recording.key] {
                        // With a value instead, iOS 18 and 26 open the page twice from these rows, and Back seems to do nothing.
                        NavigationLink {
                            RecordingView(recording: recording, start: items[index].item.startMs, playsAtOnce: true)
                        } label: {
                            row
                        }
                    } else {
                        row
                    }
                }
            } label: {
                Text("^[\(items.count) action item](inflect: true)")
            }
        }
    }
}

private struct ActionItemRow: View {
    let text: String
    let time: String
    let widestTime: String

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            Text(widestTime).hidden()
                .overlay(alignment: .leading) { Text(time).fixedSize() }
                .font(.subheadline)
                .monospacedDigit()
                .foregroundStyle(.secondary)
            Text(text)
        }
        .accessibilityElement(children: .combine)
    }
}
