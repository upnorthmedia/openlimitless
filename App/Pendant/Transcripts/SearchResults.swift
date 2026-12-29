import PendantKit
import ServerKit
import SwiftUI

/// A recording opened from a search or an answer, at the best place that was found in it.
struct FoundRecording: Hashable {
    let recording: Recording
    let matches: [SearchAnswer.Match]
    var playsAtOnce = false
}

/// It, with the words marked where they still are after somebody corrected some of them there.
private struct FoundRecordingView: View {
    let found: FoundRecording
    let search: RecordingSearch

    var body: some View {
        // An answer to a question says what it is based on, and isn't asked for again.
        let matches = found.playsAtOnce ? nil : search.matches(in: found.recording.key)
        RecordingView(recording: found.recording, matches: matches ?? found.matches, playsAtOnce: found.playsAtOnce)
    }
}

/// Finds what was said, in every recording the server has a transcript of.
struct SearchView: View {
    @Environment(ServerConnection.self) private var server
    @Environment(Navigation.self) private var navigation
    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @State private var search = RecordingSearch()
    @State private var path = NavigationPath()

    /// What ends one search and starts the next.
    private struct Asked: Equatable {
        let query: String
        let timesCorrected: Int
    }

    var body: some View {
        NavigationStack(path: $path) {
            // Adding the field makes the list a new page. The path and the way to a recording are
            // outside it, so one that is open stays open when the server stops accepting this iPhone.
            ZStack {
                if server.isPaired {
                    list.searchable(text: $search.text, placement: Self.fieldPlacement, prompt: "Search recordings")
                } else {
                    list
                }
            }
            .searchScreen("Search")
            .navigationDestination(for: FoundRecording.self) { FoundRecordingView(found: $0, search: search) }
            .navigationDestination(for: AskedQuestion.self) { AnswerView(asked: $0) }
        }
        // What one server found says nothing about another.
        .onChange(of: server.isPaired ? server.serverID : nil) { search.text = "" }
        .onChange(of: navigation.wantedSearch, initial: true) {
            guard let words = navigation.wantedSearch else { return }
            path = NavigationPath()
            search.text = words
            navigation.wantedSearch = nil
        }
        .task(id: Asked(query: search.query, timesCorrected: summaries.timesCorrected)) {
            await search.run(on: server, recordings: { Set(model.recordings.filter { $0.duration > 0 }.map(\.key)) })
        }
    }

    /// The menu holds the field from iOS 26 on. Before it, the field would hide until the page is pulled down.
    private static var fieldPlacement: SearchFieldPlacement {
        if #available(iOS 26, *) { .automatic } else { .navigationBarDrawer(displayMode: .always) }
    }

    private var list: some View {
        List {
            Group {
                switch server.state {
                case .paired where !search.query.isEmpty:
                    SearchResults(search: search) { path.append(AskedQuestion(text: search.query)) }
                case .paired:
                    Notice("Find what was said", detail: "Search looks through the words in your transcripts.").band(top: 10)
                case .notPaired: needsServer("Search looks through transcripts, and your server makes those. Connect to it in Settings.")
                case .refused: needsServer(ServerError.deviceRefused.localizedDescription)
                case .unreadable: needsServer("The saved connection can't be read right now.")
                }
            }
            .edgeToEdge()
        }
        .listOfBands()
    }

    private func needsServer(_ reason: String) -> some View {
        Notice("Search needs your server", detail: reason) {
            Button("Open Settings", action: navigation.openSettings).filledButton()
        }
        .band(top: 10)
    }
}

extension ServerConnection {
    var isPaired: Bool { if case .paired = state { true } else { false } }
}

/// What a search found: the answer in the page's band, and under it where it was said.
struct SearchResults: View {
    let search: RecordingSearch
    /// Asks the server the same words as a question.
    let ask: () -> Void

    @Environment(AppModel.self) private var model

    var body: some View {
        // The server may have answered before it heard of a deletion.
        let results = search.results.filter { !$0.recording.isDeleted(model.hidden) }
        VStack(alignment: .leading, spacing: 16) {
            switch search.state {
            case .searching: ProgressView("Searching").frame(maxWidth: .infinity).padding(.vertical, 24)
            case .found where results.isEmpty: nothing(for: search.query, untranscribed: nil)
            case .found:
                VStack(alignment: .leading, spacing: 4) {
                    PageName(search.isUpToDate ? Self.count(results) : "Searching")
                    if search.isUpToDate, let more = about(results) { Text(more).font(.detail).foregroundStyle(.secondary) }
                }
            case .nothing(let query, let untranscribed): nothing(for: query, untranscribed: untranscribed)
            case .failed(let error): ServerProblem(error: error, title: "Can't search")
            }
            if search.canAsk { AskRow(question: search.query, ask: ask) }
        }
        .band(top: 10)
        let recordings = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
        ForEach(results, id: \.recording.id) { result in
            SearchResultRow(result: result, recording: recordings[result.recording.key], timesSaid: result.timesSaid(search.query))
                .overlay(alignment: .bottom) {
                    if result.recording.id != results.last?.recording.id { Hairline().padding(.leading, Grid.margin) }
                }
        }
    }

    private func nothing(for query: String, untranscribed: Int?) -> some View {
        Notice("No results for “\(query)”", detail: Self.advice(untranscribed))
    }

    private static func count(_ results: [SearchAnswer.Result]) -> String {
        let isPartial = results.contains { $0.missingWord != nil }
        return switch results.count {
        case RecordingSearch.limit...: "The \(results.count) best \(isPartial ? "partial " : "")matches"
        case 1: isPartial ? "1 partial match" : "Found in 1 recording"
        default: isPartial ? "\(results.count) partial matches" : "Found in \(results.count) recordings"
        }
    }

    /// How often it was said, where the answer tells, and which recording comes first.
    private func about(_ results: [SearchAnswer.Result]) -> String? {
        let times = results.map { $0.timesSaid(search.query) }
        let said = times.contains(nil) ? nil : Self.said(times.reduce(0) { $0 + ($1 ?? 0) })
        let order = results.count > 1 ? said == nil ? "Best match first" : "best match first" : nil
        let parts = [said, order].compactMap(\.self)
        return parts.isEmpty ? nil : parts.joined(separator: ", ")
    }

    fileprivate static func said(_ times: Int) -> String { times == 1 ? "Said once" : "Said \(times) times" }

    private static func advice(_ untranscribed: Int?) -> String {
        switch untranscribed {
        case nil: "Search finds words only in recordings that have a transcript."
        case 0: "Try other words for what was said."
        case 1: "1 recording doesn't have a transcript yet, so search can't find words in it."
        case let count?: "\(count) recordings don't have a transcript yet, so search can't find words in them."
        }
    }
}

private extension RecordingSearch {
    var results: [SearchAnswer.Result] { if case .found(let results) = state { results } else { [] } }
}

extension ServerRecording {
    /// Such as "Yesterday, 9:04 AM".
    /// - Parameter recording: the same one on this iPhone, if it is there.
    func dayAndTime(_ recording: Recording?) -> String {
        guard let start = recording?.startedAt ?? startedAt else { return "Recording \(firstPage), date unknown" }
        return "\(start.dayTitle), \(start.clockTime)"
    }
}

/// When it was said, and beside that in which recording and the words around it.
private struct SearchResultRow: View {
    let result: SearchAnswer.Result
    /// Nil when only the server has it.
    let recording: Recording?
    /// Nil when the answer doesn't tell.
    let timesSaid: Int?

    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.dynamicTypeSize) private var textSize
    @Environment(\.legibilityWeight) private var weight

    var body: some View {
        if let recording {
            // The row draws its own, on the line of the title.
            NavigationLink(value: FoundRecording(recording: recording, matches: result.matches)) { row }
                .navigationLinkIndicatorVisibility(.hidden)
        } else {
            row
        }
    }

    private var row: some View {
        Ledger {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(title).font(.rowTitle)
                    Text(snippet).font(.snippet).lineSpacing(4)
                    ForEach(notes, id: \.self) { Text($0).font(.small).foregroundStyle(.secondary) }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                if recording != nil { Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary) }
            }
        } lead: {
            let layout = textSize.isAccessibilitySize
                ? AnyLayout(Flow(spacing: 12, lineSpacing: 2)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 3))
            layout {
                Text(day).font(.detailStrong)
                if let time { Text(time.whole).font(.small).monospacedDigit().foregroundStyle(.secondary) }
            }
        }
        .padding(.vertical, 16)
        .padding(.horizontal, Grid.margin)
        .contentShape(.rect)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(([title, day, time.map { "At \($0)" }, result.snippet] + notes).compactMap(\.self).joined(separator: ", "))
    }

    /// Without one, when the recording began. The column has the day, and the time of what was said.
    private var title: String {
        if let title = summaries.title(of: result.recording.key, without: model.hidden) ?? result.recording.title { return title }
        return start.map { "Recorded at \($0.clockTime)" } ?? "Recording \(result.recording.firstPage)"
    }

    private var start: Date? { recording?.startedAt ?? result.recording.startedAt }

    private var day: String { start?.shortDayTitle ?? "Date unknown" }

    /// When the words were said, and not when the recording began.
    private var time: String? {
        result.matches.first.map { result.recording.time(at: $0.startMs, saidAt: $0.saidAt, in: recording) }
    }

    private var notes: [String] {
        [
            timesSaid.flatMap { $0 > 1 ? SearchResults.said($0) : nil },
            result.missingWord.map { "“\($0)” wasn't found here." },
            recording == nil ? "This recording isn't on this iPhone." : nil,
        ].compactMap(\.self)
    }

    private var snippet: AttributedString {
        var snippet = AttributedString(result.snippet)
        for match in result.snippetMatches {
            if let range = Range(match, in: snippet) { snippet[range].markAsMatch(in: AppType.snippetStrong.font(weight)) }
        }
        return snippet
    }
}

private extension Date {
    /// "Today", "Yesterday" or "Dec 22", for the narrow column.
    var shortDayTitle: String {
        let calendar = Calendar.current
        if calendar.isDateInToday(self) || calendar.isDateInYesterday(self) { return dayTitle }
        let date = Date.FormatStyle.dateTime.month(.abbreviated).day()
        return formatted(calendar.isDate(self, equalTo: .now, toGranularity: .year) ? date : date.year())
    }
}
