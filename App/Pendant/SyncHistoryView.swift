import PendantKit
import SwiftUI

/// Every sync the app has run, newest first: when it started, what started it, what it
/// moved and how it ended. Syncs that ran with the app in the background say so, which
/// makes this the place to see what happened while nobody was looking.
struct SyncHistoryView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        List {
            ForEach(days, id: \.title) { day in
                Section {
                    ForEach(day.syncs) { SyncRow(sync: $0) }
                } header: {
                    SectionTitle(day.title)
                }
            }
        }
        .overlay {
            if model.syncs.isEmpty {
                ContentUnavailableView(
                    "No syncs yet", systemImage: "clock.arrow.circlepath",
                    description: Text("Each sync with your pendant is listed here, including those that run in the background.")
                )
            }
        }
        .navigationTitle("Sync history")
        .navigationBarTitleDisplayMode(.inline)
    }

    private var days: [(title: String, syncs: [SyncRecord])] {
        var days: [(title: String, syncs: [SyncRecord])] = []
        for sync in model.syncs {
            let title = sync.startedAt.dayTitle
            if days.last?.title == title {
                days[days.count - 1].syncs.append(sync)
            } else {
                days.append((title, [sync]))
            }
        }
        return days
    }
}

private struct SyncRow: View {
    let sync: SyncRecord
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if typeSize.isAccessibilitySize {
                time
                trigger
            } else {
                HStack(alignment: .firstTextBaseline) {
                    time
                    Spacer()
                    trigger
                }
            }
            Text(pages).font(.subheadline).monospacedDigit()
            note(ending.text, symbol: ending.symbol)
                .foregroundStyle(ending.isProblem ? AnyShapeStyle(.primary) : AnyShapeStyle(.secondary))
            if sync.inBackground {
                note("In background", symbol: "moon").foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("sync")
    }

    /// A `Label` in a list row sets its text in from the row's other lines.
    private func note(_ text: String, symbol: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: symbol).imageScale(.small).accessibilityHidden(true)
            Text(text)
        }
        .font(.subheadline)
    }

    private var time: some View {
        Text(sync.startedAt.formatted(date: .omitted, time: .standard)).font(.headline).monospacedDigit()
    }

    private var trigger: some View {
        Text(triggerName).font(.subheadline).foregroundStyle(.secondary)
    }

    private var triggerName: String {
        switch sync.trigger {
        case .connected: "Pendant connected"
        case .restored: "Link restored by iOS"
        case .opened: "App opened"
        case .manual: "Sync now"
        case .pendantUpdate: "Pendant update"
        }
    }

    private var pages: String {
        "\(Self.count(sync.pagesCopied)) copied, \(sync.pagesFreed) cleared"
    }

    private var ending: (text: String, symbol: String, isProblem: Bool) {
        switch sync.ending {
        case nil: ("Running", "arrow.triangle.2.circlepath", false)
        // None are missing when an earlier copy is saved that can't be relied on.
        case .finished(let missing) where missing > 0 || sync.heldUp != nil:
            (["Finished\(duration).", missing > 0 ? "\(Self.count(missing)) didn't arrive." : nil, sync.heldUp?.note]
                .compactMap(\.self).joined(separator: " "),
             "exclamationmark.triangle", true)
        case .finished: ("Finished\(duration)", "checkmark", false)
        case .failed(let message): (FailureWords(message).title, "exclamationmark.triangle", true)
        case .stopped: ("Stopped when the pendant was disconnected in the app", "stop.circle", false)
        case .interrupted: ("Cut off when the app stopped running", "exclamationmark.triangle", true)
        }
    }

    private var duration: String {
        guard let endedAt = sync.endedAt else { return "" }
        let seconds = max(1, endedAt.timeIntervalSince(sync.startedAt).rounded())
        let length = Duration.seconds(seconds)
            .formatted(.units(allowed: [.hours, .minutes, .seconds], width: .abbreviated, maximumUnitCount: 2))
        return " in \(length)"
    }

    private static func count(_ pages: Int) -> String {
        pages == 1 ? "1 page" : "\(pages) pages"
    }
}
