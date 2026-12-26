import PendantKit
import ServerKit
import SwiftUI

/// Every recording by day, and above them what the pendant needs from you, if anything.
struct RecordingsView: View {
    @Environment(AppModel.self) private var model
    @State private var selecting = Selecting()

    var body: some View {
        NavigationStack {
            List(selection: $selecting.picked) {
                if model.storageProblem != nil {
                    Section { StorageProblemRow() }
                } else if let alert = model.pendant.alert, !isEmpty || model.pendant.link == .connected {
                    // With no recordings, why there is no link fills the page instead.
                    Section { AlertRow(alert: alert).tint(Color(.accent)) }
                }
                ForEach(days, id: \.title) { day in
                    Section {
                        ForEach(day.recordings) { recording in
                            NavigationLink(value: recording) { RecordingRow(recording: recording) }
                                .selectionDisabled(recording.duration == 0)
                        }
                    } header: {
                        DayTitle(title: day.title, selecting: day.title == days.first?.title ? selecting : nil)
                    }
                }
                if isEmpty { MiddleOfPage { NoRecordings() } }
            }
            .refreshable { await model.syncUntilDone() }
            .selects(selecting, from: model.recordings)
            .mainScreen("Recordings")
            .navigationDestination(for: Recording.self) { RecordingView(recording: $0) }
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
    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 4) {
                Text("Could not save recordings").font(.headline)
                Text("Your pendant keeps what isn't saved yet. Check that this iPhone has free space, then close the app and open it again.")
                    .font(.subheadline)
            }
        } icon: {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.red)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

/// How to get the first recording, in the middle of the page where the recordings will be.
private struct NoRecordings: View {
    @Environment(AppModel.self) private var model
    @Environment(SampleMode.self) private var samples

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
                if !model.isSample {
                    Button("Try sample recordings", action: samples.open)
                        .fontWeight(.semibold)
                        .multilineTextAlignment(.center)
                        .controlSize(.large)
                }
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
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let backup = model.backup?.state(of: recording)
        let layout = textSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading)) : AnyLayout(HStackLayout())
        layout {
            VStack(alignment: .leading, spacing: 4) {
                Text(recording.title).font(.headline)
                if let backup, backup != .backedUp { BackupLabel(state: backup) }
            }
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
