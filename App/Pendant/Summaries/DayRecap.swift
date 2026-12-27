import PendantKit
import ServerKit
import SwiftUI

/// A recording that opens and plays from the second something was said.
struct RecordingMoment: Hashable {
    let recording: Recording
    let milliseconds: Int
}

/// What happened on a day, as rows above its recordings. What's left to do is folded, because a full
/// day can have dozens and the recordings come after it.
struct DayRecap: View {
    static let variant = UserDefaults.standard.integer(forKey: "RecapVariant")
    @Environment(\.openMoment) private var openMoment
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
            let times = items.map { recording, _ in
                onThisIPhone[recording.key]?.title ?? recording.startedAt?.formatted(date: .omitted, time: .shortened) ?? ""
            }
            let widest = times.max { $0.count < $1.count } ?? ""
            if Self.variant == 3 {
                Button { isOpen.toggle() } label: { Text("^[\(items.count) action item](inflect: true)") }
                if isOpen { rows(items, onThisIPhone, times, widest) }
            } else {
            DisclosureGroup(isExpanded: $isOpen) {
                rows(items, onThisIPhone, times, widest)
            } label: {
                Text("^[\(items.count) action item](inflect: true)")
            }
            }
        }
    }

    @ViewBuilder private func rows(_ items: [(recording: ServerRecording, item: Recap.ActionItem)], _ onThisIPhone: [RecordingKey: Recording], _ times: [String], _ widest: String) -> some View {
                ForEach(items.indices, id: \.self) { index in
                    let row = ActionItemRow(text: items[index].item.text, time: times[index], widestTime: widest)
                    if let recording = onThisIPhone[items[index].recording.key] {
                        let moment = RecordingMoment(recording: recording, milliseconds: items[index].item.startMs)
                        switch Self.variant {
                        case 1: NavigationLink(value: moment) { row }.selectionDisabled()
                        case 4: NavigationLink(value: moment) { row }.buttonStyle(.plain)
                        case 5: Button { openMoment(moment) } label: { row }
                        case 6: NavigationLink(value: moment) { row }.id(moment)
                        case 7: NavigationLink { RecordingView(recording: moment.recording, start: moment.milliseconds, playsAtOnce: true) } label: { row }
                        case 8:
                            Button { openMoment(moment) } label: {
                                HStack {
                                    row
                                    Spacer()
                                    Image(systemName: "chevron.forward").font(.footnote.weight(.semibold)).foregroundStyle(.tertiary)
                                }
                                .foregroundStyle(Color.primary)
                            }
                        default: NavigationLink(value: moment) { row }
                        }
                    } else {
                        row
                    }
                }
    }
}

extension EnvironmentValues { @Entry var openMoment: (RecordingMoment) -> Void = { _ in } }
extension View {
    @ViewBuilder func recapSelection() -> some View {
        if DayRecap.variant == 1 || DayRecap.variant == 2 { self } else { selectionDisabled() }
    }
}

private struct ActionItemRow: View {
    let text: String
    /// Its recording's, as in the list below.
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
