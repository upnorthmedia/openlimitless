import PendantKit
import ServerKit
import SwiftUI

/// A recording that opens and plays from the second something was said.
struct RecordingMoment: Hashable {
    let recording: Recording
    let milliseconds: Int
}

/// The same from a link, which opens there and leaves playing to the person: a link can be pressed
/// anywhere, and any app or web page can hold one.
struct LinkedMoment: Hashable {
    let moment: RecordingMoment
    /// Pressing the same link again goes back to its second.
    let id = UUID()
}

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
            let times = items.map { recording, item in
                recording.time(at: item.startMs, saidAt: item.saidAt, in: onThisIPhone[recording.key])
            }
            let widest = times.max { $0.count < $1.count } ?? ""
            DisclosureGroup(isExpanded: $isOpen) {
                ForEach(items.indices, id: \.self) { index in
                    let item = items[index].item
                    let row = ActionItemRow(text: item.text, time: times[index], widestTime: widest)
                    if let recording = onThisIPhone[items[index].recording.key] {
                        // With a value instead, iOS 18 and 26 open the page twice from these rows, and Back seems to do nothing.
                        NavigationLink {
                            RecordingView(recording: recording, start: item.startMs, playsAtOnce: true)
                        } label: {
                            row.offersToReminders(item.text, saidAt: item.startMs, in: recording)
                        }
                        // On iOS 18, VoiceOver's press on the row would otherwise land on its Reminders button.
                        .accessibilityActivationPoint(UnitPoint(x: 0.3, y: 0.3))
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
