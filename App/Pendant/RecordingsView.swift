import PendantKit
import ServerKit
import SwiftUI

/// Every recording by day, and above them what the pendant needs from you, if anything.
struct RecordingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(Navigation.self) private var navigation
    @State private var selecting = Selecting()
    /// Why a link opened nothing.
    @State private var missing: MissingRecording?
    /// The recaps whose action items are unfolded.
    @State private var openRecaps: Set<String> = []
    @AppStorage("ShowsRecordingsWithoutWords") private var showsWordless = false
    /// The samples go without changing how the person's own list looks.
    @State private var showsWordlessSamples = false

    var body: some View {
        let listed = listed
        let recaps = summaries.recaps(for: listed.map(\.key), without: model.hidden)
        let days = days(of: listed)
        @Bindable var navigation = navigation
        NavigationStack(path: $navigation.recordingsPath) {
            List(selection: selecting.selection(from: listed)) {
                if model.storageProblem != nil {
                    Section { StorageProblemRow() }
                } else if let alert = model.pendant.alert, !isEmpty || model.pendant.link == .connected {
                    // With no recordings, why there is no link fills the page instead.
                    Section { AlertRow(alert: alert).tint(Color(.accent)) }
                }
                if model.recordings.contains(where: isWordless) {
                    Section {
                        Toggle("Show recordings without words", isOn: model.isSample ? $showsWordlessSamples : $showsWordless)
                            .toggleStyle(SwitchInGreen())
                            .selectionDisabled()
                    }
                }
                ForEach(days, id: \.title) { day in
                    let dayRecaps = day.recordings.flatMap { recaps[$0.key] ?? [] }
                    // In a section of its own, or an unfolded action item reads as one more recording.
                    if !dayRecaps.isEmpty {
                        Section {
                            ForEach(dayRecaps, id: \.day) { recap in
                                DayRecap(recap: recap, recordings: model.recordings, isOpen: isOpen(recap))
                                    .selectionDisabled()
                            }
                        } header: {
                            title(of: day.title, isFirst: day.title == days.first?.title)
                        }
                    }
                    Section {
                        ForEach(day.recordings) { recording in
                            Group {
                                // Once a recording was opened, the list opens most rows that are tapped to pick them,
                                // as long as they are links.
                                if selecting.isOn {
                                    RecordingRow(recording: recording)
                                        .accessibilityElement(children: .combine)
                                        .accessibilityAddTraits(.isButton)
                                } else {
                                    NavigationLink(value: recording) { RecordingRow(recording: recording) }
                                }
                            }
                            .selectionDisabled(recording.duration == 0)
                        }
                    } header: {
                        if dayRecaps.isEmpty { title(of: day.title, isFirst: day.title == days.first?.title) }
                    }
                }
                if isEmpty {
                    MiddleOfPage { NoRecordings() }
                } else if listed.isEmpty, model.hasReadRecordings {
                    ContentUnavailableView(
                        "No words found", systemImage: "waveform",
                        description: Text("Your server didn't hear anyone speak in your recordings.")
                    )
                    .listRowBackground(Color.clear)
                }
            }
            .refreshable { await model.syncUntilDone() }
            .selects(selecting, from: listed)
            .mainScreen("Recordings")
            .navigationDestination(for: Recording.self) { RecordingView(recording: $0) }
            .navigationDestination(for: LinkedMoment.self) {
                RecordingView(recording: $0.moment.recording, start: $0.moment.milliseconds).id($0.id)
            }
            .navigationDestination(for: LatestRecording.self) {
                RecordingView(recording: $0.recording, playsAtOnce: true).id($0)
            }
        }
        .onChange(of: navigation.wantedRecording, initial: true) { openWanted() }
        .onChange(of: model.hasReadRecordings) { openWanted() }
        .alert(
            missing?.title ?? "", isPresented: Binding { missing != nil } set: { if !$0 { missing = nil } }, presenting: missing
        ) { _ in
            Button("Close") {}
        } message: {
            Text($0.detail)
        }
    }

    private func openWanted() {
        guard model.hasReadRecordings, let wanted = navigation.wantedRecording else { return }
        navigation.wantedRecording = nil
        switch wanted {
        case .latest:
            if let latest = model.latestPlayable { open(LatestRecording(latest)) }
        case .moment(let link):
            guard let recording = model.recordings.first(where: { $0.key == link.recording }) else {
                missing = MissingRecording(link.recording, deletions: model.deletions)
                return
            }
            open(LinkedMoment(moment: RecordingMoment(recording: recording, milliseconds: link.milliseconds)))
        }
    }

    private func open(_ page: some Hashable) {
        selecting.stop()
        navigation.recordingsPath = NavigationPath([page])
    }

    private func title(of day: String, isFirst: Bool) -> DayTitle { DayTitle(title: day, selecting: isFirst ? selecting : nil) }

    private func isOpen(_ recap: Recap) -> Binding<Bool> {
        Binding { openRecaps.contains(recap.day) } set: { isOpen in
            if isOpen { openRecaps.insert(recap.day) } else { openRecaps.remove(recap.day) }
        }
    }

    private var isEmpty: Bool { model.hasReadRecordings && model.recordings.isEmpty }

    /// Without those in which nobody spoke, unless the person asked for them. One that waits for its words stays.
    private var listed: [Recording] {
        (model.isSample ? showsWordlessSamples : showsWordless) ? model.recordings : model.recordings.filter { !isWordless($0) }
    }

    private func isWordless(_ recording: Recording) -> Bool {
        summaries.isWordless(recording.key, lastPage: recording.pages.upperBound)
    }

    private func days(of recordings: [Recording]) -> [(title: String, recordings: [Recording])] {
        var days: [(title: String, recordings: [Recording])] = []
        for recording in recordings {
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

private enum MissingRecording {
    case notHere, deleted(Deletions.Fate)

    @MainActor init(_ recording: RecordingKey, deletions: Deletions?) {
        self = deletions?.fate(of: recording).map(Self.deleted) ?? .notHere
    }

    var title: String {
        switch self {
        case .notHere: "This recording isn't on this iPhone"
        case .deleted: "This recording was deleted"
        }
    }

    var detail: String {
        switch self {
        case .notHere: "The link works on the iPhone that has the recording."
        case .deleted(.canBePutBack): "You can put it back, under Recently deleted in Settings."
        case .deleted(.isNotHere): "If another iPhone of yours still has it, you can put it back there, under Recently deleted in Settings."
        case .deleted(.isOver): "Nobody can put it back."
        }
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
    @Environment(AppModel.self) private var model

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 4) {
                Text(model.needsNewerApp ? "Update Wordfob" : "Could not save recordings").font(.headline)
                Text(model.needsNewerApp
                    ? "A newer version saved your recordings, and this one can't open them. They're still on this iPhone, and your pendant keeps what isn't saved yet."
                    : "Your pendant keeps what isn't saved yet. Check that this iPhone has free space, then close the app and open it again.")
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
            if let title = summaries.title(of: recording.key, without: model.hidden) { Text(title) }
            if let backup, backup != .backedUp { BackupLabel(state: backup) }
        }
    }
}

extension Recording {
    var title: String {
        startedAt?.formatted(date: .omitted, time: .shortened) ?? "Recording \(pages.lowerBound)"
    }

    var durationText: String { Self.text(for: duration) }

    static func text(for duration: TimeInterval) -> String {
        Duration.seconds(duration).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .abbreviated, maximumUnitCount: 2))
    }
}
