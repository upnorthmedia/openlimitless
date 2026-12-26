import PendantKit
import ServerKit
import SwiftUI

/// Every recording by day, and above them what the pendant needs from you, if anything.
struct RecordingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    /// The recaps whose action items are unfolded.
    @State private var openRecaps: Set<String> = []

    var body: some View {
        let recaps = summaries.recaps(for: model.recordings.map(\.key))
        NavigationStack {
            List {
                if let problem = model.storageProblem {
                    Section { StorageProblemRow(text: problem) }
                } else if let alert = model.pendant.alert, !isEmpty || model.pendant.link == .connected {
                    // With no recordings, why there is no link fills the page instead.
                    Section { AlertRow(alert: alert) }
                }
                ForEach(days, id: \.title) { day in
                    let dayRecaps = day.recordings.flatMap { recaps[$0.key] ?? [] }
                    // In a section of its own, or an unfolded action item reads as one more recording.
                    if !dayRecaps.isEmpty {
                        Section {
                            ForEach(dayRecaps, id: \.day) { recap in
                                DayRecap(recap: recap, recordings: model.recordings, isOpen: isOpen(recap))
                            }
                        } header: {
                            SectionTitle(day.title)
                        }
                    }
                    Section {
                        ForEach(day.recordings) { recording in
                            NavigationLink(value: recording) { RecordingRow(recording: recording) }
                        }
                    } header: {
                        if dayRecaps.isEmpty { SectionTitle(day.title) }
                    }
                }
                if isEmpty { MiddleOfPage { NoRecordings() } }
            }
            .refreshable { await model.syncUntilDone() }
            .mainScreen("Recordings")
            .navigationDestination(for: Recording.self) { RecordingView(recording: $0) }
            .navigationDestination(for: RecordingMoment.self) { RecordingView(recording: $0.recording, start: $0.milliseconds) }
        }
    }

    private func isOpen(_ recap: Recap) -> Binding<Bool> {
        Binding { openRecaps.contains(recap.day) } set: { isOpen in
            if isOpen { openRecaps.insert(recap.day) } else { openRecaps.remove(recap.day) }
        }
    }

    private var isEmpty: Bool { model.hasReadRecordings && model.recordings.isEmpty }

    private var days: [(title: String, recordings: [Recording])] {
        var days: [(title: String, recordings: [Recording])] = []
        for recording in model.recordings {
            let title = recording.startedAt?.dayTitle ?? "Date unknown"
            if days.last?.title == title {
                days[days.count - 1].recordings.append(recording)
            } else {
                days.append((title, [recording]))
            }
        }
        return days
    }
}

extension Date {
    /// "Today", "Yesterday", then the full date.
    var dayTitle: String {
        if Calendar.current.isDateInToday(self) { return "Today" }
        if Calendar.current.isDateInYesterday(self) { return "Yesterday" }
        return formatted(.dateTime.weekday(.wide).month(.wide).day().year())
    }
}

private struct StorageProblemRow: View {
    let text: String

    var body: some View {
        IconColumn { Text(text) } icon: { Image(systemName: "exclamationmark.triangle").foregroundStyle(.red) }
    }
}

/// How to get the first recording, in the middle of the page where the recordings will be.
private struct NoRecordings: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let link = model.pendant.link
        if link != .connected {
            ContentUnavailableView {
                Label(link.title, systemImage: link.symbolName)
            } description: {
                if let detail = link.detail { Text(detail) }
            } actions: {
                // Here iOS makes buttons smaller than a finger.
                PendantAction().controlSize(.large)
            }
        } else if case .running(let done, let total) = model.pendant.sync {
            SyncProgress(done: done, total: total).padding(.horizontal, 40)
        } else {
            ContentUnavailableView(
                "No recordings yet", systemImage: "waveform",
                description: Text("Wear your pendant and talk. Recordings appear here after they sync.")
            )
        }
    }
}

private struct RecordingRow: View {
    let recording: Recording

    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let backup = model.backup?.state(of: recording)
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
        VStack(alignment: .leading, spacing: 4) {
            layout {
                Text(recording.title).font(.headline)
                if !textSize.isAccessibilitySize { Spacer() }
                HStack(alignment: .lastTextBaseline) {
                    if recording.duration > 0 {
                        Text(recording.durationText).foregroundStyle(.secondary).monospacedDigit()
                    } else {
                        Label("Encrypted", systemImage: "lock").foregroundStyle(.secondary)
                    }
                    if backup == .backedUp {
                        Image(systemName: "checkmark").imageScale(.small).foregroundStyle(.secondary).accessibilityLabel("Backed up")
                    }
                }
            }
            if let title = summaries.title(of: recording.key) { Text(title) }
            if let backup, backup != .backedUp { BackupLabel(state: backup) }
        }
    }
}

extension Recording {
    var title: String {
        startedAt?.formatted(date: .omitted, time: .shortened) ?? "Recording \(pages.lowerBound)"
    }

    var durationText: String {
        Duration.seconds(duration).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .abbreviated, maximumUnitCount: 2))
    }
}
