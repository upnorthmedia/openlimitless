import PendantKit
import ServerKit
import SwiftUI

struct HomeView: View {
    @Environment(AppModel.self) private var model
    @State private var search = RecordingSearch()

    var body: some View {
        NavigationStack {
            List {
                if search.query.isEmpty {
                    if let problem = model.storageProblem {
                        Section { Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.red) }
                    }
                    Section {
                        PendantCard()
                        NavigationLink {
                            SyncHistoryView()
                        } label: {
                            Label("Sync history", systemImage: "clock.arrow.circlepath")
                        }
                    }
                    Section {
                        BackupRow()
                        ServerRow()
                    }
                    ForEach(days, id: \.title) { day in
                        Section(day.title) {
                            ForEach(day.recordings) { recording in
                                NavigationLink(value: recording) { RecordingRow(recording: recording) }
                            }
                        }
                    }
                } else {
                    SearchResults(search: search)
                }
            }
            .searchesRecordings(search)
            .overlay(alignment: .bottom) {
                if search.query.isEmpty, model.recordings.isEmpty, model.pendant.link == .connected, case .finished = model.pendant.sync {
                    ContentUnavailableView(
                        "No recordings yet", systemImage: "waveform",
                        description: Text("Wear your pendant and talk. Recordings appear here after they sync.")
                    )
                    .containerRelativeFrame(.vertical) { height, _ in height * 0.55 }
                }
            }
            .navigationTitle("Pendant")
            .navigationDestination(for: Recording.self) { RecordingView(recording: $0) }
            .navigationDestination(for: FoundRecording.self) { RecordingView(recording: $0.recording, matches: $0.matches) }
        }
    }

    private var days: [(title: String, recordings: [Recording])] {
        var days: [(title: String, recordings: [Recording])] = []
        for recording in model.recordings {
            let title = recording.startedAt.map(Self.dayTitle) ?? "Date unknown"
            if days.last?.title == title {
                days[days.count - 1].recordings.append(recording)
            } else {
                days.append((title, [recording]))
            }
        }
        return days
    }

    static func dayTitle(_ date: Date) -> String {
        if Calendar.current.isDateInToday(date) { return "Today" }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday" }
        return date.formatted(.dateTime.weekday(.wide).month(.wide).day().year())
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
            HStack {
                if recording.duration > 0 {
                    Text(recording.durationText).foregroundStyle(.secondary).monospacedDigit()
                } else {
                    Label("Encrypted", systemImage: "lock").foregroundStyle(.secondary)
                }
                if backup == .backedUp {
                    Image(systemName: "checkmark").foregroundStyle(.secondary).accessibilityLabel("Backed up")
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
