import PendantKit
import ServerKit
import SwiftUI

/// Every recording by day, and above them what the pendant needs from you, if anything. Each day opens with a band.
struct RecordingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(Navigation.self) private var navigation
    @State private var selecting = Selecting()
    /// Why a link opened nothing.
    @State private var missing: MissingRecording?
    /// The days whose whole recap shows, and those whose to-dos all do.
    @State private var openDays: Set<String> = []
    @State private var openToDos: Set<String> = []
    @AppStorage("ShowsRecordingsWithoutWords") private var showsWordless = false
    /// The samples go without changing how the person's own list looks.
    @State private var showsWordlessSamples = false

    var body: some View {
        let listed = listed
        let days = days(of: listed)
        @Bindable var navigation = navigation
        NavigationStack(path: $navigation.recordingsPath) {
            ScrollViewReader { page in
                List(selection: selecting.selection(from: listed)) {
                    Group {
                        notices(days)
                        ForEach(days) { day in
                            band(of: day, isFirst: day.id == days.first?.id, on: page)
                            if day.id == days.first?.id { wordlessSwitch }
                            ForEach(day.recordings) { recording in row(recording, of: day) }
                        }
                        if days.isEmpty { wordlessSwitch }
                    }
                    .edgeToEdge()
                }
                .listOfBands()
            }
            .refreshable { await model.syncUntilDone() }
            .selects(selecting, from: listed)
            .mainScreen("Recordings")
            .navigationDestination(for: Recording.self) { RecordingView(recording: $0) }
            .navigationDestination(for: RecordingMoment.self) {
                RecordingView(recording: $0.recording, start: $0.milliseconds, playsAtOnce: true)
            }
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

    /// What needs you, or what there is to say instead of recordings.
    @ViewBuilder private func notices(_ days: [Day]) -> some View {
        if model.storageProblem != nil {
            StorageProblem().band(top: 10).selectionDisabled()
            Hairline().onTheBand().selectionDisabled()
        } else if let alert = model.pendant.alert, !isEmpty || model.pendant.link == .connected {
            // With no recordings, why there is no link leads the page instead.
            AlertRow(alert: alert).band(top: 10).selectionDisabled()
            Hairline().onTheBand().selectionDisabled()
        }
        if isEmpty {
            NoRecordings().selectionDisabled()
        } else if days.isEmpty, model.hasReadRecordings {
            Notice("No words found", detail: "Your server didn't hear anyone speak in your recordings.").band(top: 10).selectionDisabled()
        }
    }

    @ViewBuilder private func band(of day: Day, isFirst: Bool, on page: ScrollViewProxy) -> some View {
        DayBand(
            title: day.title, recordings: day.recordings, news: day.news, isToday: day.isToday, isOpen: isOpen($openDays, day),
            selecting: isFirst ? selecting : nil,
            find: { recording in withAnimation { page.scrollTo(recording.id, anchor: UnitPoint(x: 0.5, y: 0.3)) } }
        )
        .selectionDisabled()
        if !day.news.toDos.isEmpty, day.isToday || openDays.contains(day.id) {
            // An earlier day's were asked for, so none of them is folded.
            ToDoBand(toDos: day.news.toDos, isOpen: day.isToday ? isOpen($openToDos, day) : nil) { toDo in
                if let recording = toDo.recording {
                    navigation.recordingsPath.append(RecordingMoment(recording: recording, milliseconds: toDo.milliseconds))
                }
            }
            .selectionDisabled()
        }
    }

    private func isOpen(_ days: Binding<Set<String>>, _ day: Day) -> Binding<Bool> {
        Binding { days.wrappedValue.contains(day.id) } set: { isOpen in
            if isOpen { days.wrappedValue.insert(day.id) } else { days.wrappedValue.remove(day.id) }
        }
    }

    @ViewBuilder private var wordlessSwitch: some View {
        if model.recordings.contains(where: isWordless) {
            VStack(spacing: 0) {
                Toggle(isOn: model.isSample ? $showsWordlessSamples : $showsWordless) {
                    Text("Show recordings without words").font(.words)
                }
                .toggleStyle(SwitchInGreen())
                .padding(.horizontal, Grid.margin)
                .padding(.vertical, 8)
                .frame(minHeight: 48)
                Hairline().padding(.leading, Grid.margin)
            }
            .selectionDisabled()
        }
    }

    private func row(_ recording: Recording, of day: Day) -> some View {
        let row = RecordingRow(recording: recording, toDos: day.toDoCounts[recording.key] ?? 0)
        return Group {
            // Once a recording was opened, the list opens most rows that are tapped to pick them, as long as they
            // are links.
            if selecting.isOn {
                row.accessibilityAddTraits(.isButton)
            } else {
                // The row draws its own, on the line of the title.
                NavigationLink(value: recording) { row }.navigationLinkIndicatorVisibility(.hidden)
            }
        }
        .overlay(alignment: .bottom) { if recording.id != day.recordings.last?.id { Hairline().padding(.leading, Grid.margin) } }
        .padding(.bottom, recording.id == day.recordings.last?.id ? 12 : 0)
        .selectionDisabled(recording.duration == 0)
    }

    private var isEmpty: Bool { model.hasReadRecordings && model.recordings.isEmpty }

    /// Without those in which nobody spoke, unless the person asked for them. One that waits for its words stays.
    private var listed: [Recording] {
        (model.isSample ? showsWordlessSamples : showsWordless) ? model.recordings : model.recordings.filter { !isWordless($0) }
    }

    private func isWordless(_ recording: Recording) -> Bool {
        summaries.isWordless(recording.key, lastPage: recording.pages.upperBound)
    }

    private struct Day: Identifiable {
        /// "Today", or the day's name.
        let title: String
        let isToday: Bool
        let recordings: [Recording]
        let news: DayNews
        /// Of every recording, because a recap that stands with one day can be about recordings of the day before too.
        let toDoCounts: [RecordingKey: Int]
        /// The day itself, because "Today" is another tomorrow.
        let id: String
    }

    private func days(of recordings: [Recording]) -> [Day] {
        let recaps = summaries.recaps(for: recordings.map(\.key), without: model.hidden)
        let toDoCounts = summaries.toDoCounts(without: model.hidden)
        let onThisIPhone = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
        var days: [(start: Date?, recordings: [Recording])] = []
        for recording in recordings {
            let start = recording.startedAt.map(Calendar.current.startOfDay)
            if let last = days.last, last.start == start {
                days[days.count - 1].recordings.append(recording)
            } else {
                days.append((start, [recording]))
            }
        }
        return days.map { start, recordings in
            Day(
                title: start?.dayTitle ?? "Date unknown", isToday: start.map(Calendar.current.isDateInToday) ?? false, recordings: recordings,
                news: DayNews(recordings.flatMap { recaps[$0.key] ?? [] }, onThisIPhone), toDoCounts: toDoCounts,
                id: start?.formatted(.iso8601.year().month().day()) ?? "unknown \(recordings[0].id)"
            )
        }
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
    /// "Today", "Yesterday", then the date, with the year only when it is another one.
    var dayTitle: String {
        let calendar = Calendar.current
        if calendar.isDateInToday(self) { return "Today" }
        if calendar.isDateInYesterday(self) { return "Yesterday" }
        let date = Date.FormatStyle.dateTime.weekday(.wide).month(.wide).day()
        return formatted(calendar.isDate(self, equalTo: .now, toGranularity: .year) ? date : date.year())
    }
}

private struct StorageProblem: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 4) {
                Text(model.needsNewerApp ? "Update Wordfob" : "Could not save recordings").font(.rowTitle)
                Text(model.needsNewerApp
                    ? "A newer version saved your recordings, and this one can't open them. They're still on this iPhone, and your pendant keeps what isn't saved yet."
                    : "Your pendant keeps what isn't saved yet. Check that this iPhone has free space, then close the app and open it again.")
                    .font(.detail)
            }
        } icon: {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.red)
        }
        .accessibilityElement(children: .combine)
    }
}

/// How to get the first recording, in the band where the first day will be.
private struct NoRecordings: View {
    @Environment(AppModel.self) private var model
    @Environment(SampleMode.self) private var samples

    var body: some View {
        let link = model.pendant.link
        Group {
            if link != .connected {
                Notice(link.title, detail: link.detail) {
                    PendantAction()
                    if !model.isSample { Button("Try sample recordings", action: samples.open).outlinedButton() }
                }
            } else if case .running(let done, let total) = model.pendant.sync {
                SyncProgress(done: done, total: total)
            } else {
                Notice("No recordings yet", detail: "Wear your pendant and talk. Recordings appear here after they sync.")
            }
        }
        .band(top: 10, bottom: 24)
    }
}

extension Recording {
    var title: String {
        startedAt?.clockTime ?? "Recording \(pages.lowerBound)"
    }

    var durationText: String { Self.text(for: duration) }

    /// "1 hr 56 min"
    static func text(for duration: TimeInterval) -> String {
        Duration.seconds(duration).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .condensedAbbreviated, maximumUnitCount: 2))
    }
}
