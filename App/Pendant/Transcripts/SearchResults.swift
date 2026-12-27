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
            switch server.state {
            case .paired where !search.query.isEmpty: SearchResults(search: search)
            case .paired:
                MiddleOfPage {
                    ContentUnavailableView(
                        "Find what was said", systemImage: "magnifyingglass",
                        description: Text("Search looks through the words in your transcripts.")
                    )
                }
            case .notPaired: needsServer("Search looks through transcripts, and your server makes those. Connect to it in Settings.")
            case .refused: needsServer(ServerError.deviceRefused.localizedDescription)
            case .unreadable: needsServer("The saved connection can't be read right now.")
            }
        }
    }

    private func needsServer(_ reason: String) -> some View {
        MiddleOfPage {
            ContentUnavailableView {
                Label("Search needs your server", systemImage: "magnifyingglass")
            } description: {
                Text(reason)
            } actions: {
                Button("Open Settings", action: navigation.openSettings).filledButton().controlSize(.large)
            }
        }
    }
}

extension ServerConnection {
    var isPaired: Bool { if case .paired = state { true } else { false } }
}

/// What a search found, as sections of the Search screen's list.
struct SearchResults: View {
    let search: RecordingSearch

    @Environment(AppModel.self) private var model

    var body: some View {
        if search.canAsk { AskRow(question: search.query) }
        switch search.state {
        case .searching:
            ProgressView("Searching").frame(maxWidth: .infinity).listRowBackground(Color.clear)
        case .found(let all):
            // The server may have answered before it heard of a deletion.
            let results = all.filter { !$0.recording.isDeleted(model.hidden) }
            let recordings = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
            if results.isEmpty { nothing(for: search.query, untranscribed: nil) } else {
                Section {
                    ForEach(results, id: \.recording.id) { result in
                        SearchResultRow(result: result, recording: recordings[result.recording.key])
                    }
                } header: {
                    SectionTitle(search.isUpToDate ? Self.count(results) : "Searching")
                }
            }
        case .nothing(let query, let untranscribed): nothing(for: query, untranscribed: untranscribed)
        case .failed(let error):
            ServerProblem(error: error, title: "Can't search").listRowBackground(Color.clear)
        }
    }

    private func nothing(for query: String, untranscribed: Int?) -> some View {
        ContentUnavailableView(
            "No results for “\(query)”", systemImage: "magnifyingglass", description: Text(Self.advice(untranscribed))
        )
        .listRowBackground(Color.clear)
    }

    private static func count(_ results: [SearchAnswer.Result]) -> String {
        let isPartial = results.contains { $0.missingWord != nil }
        return switch results.count {
        case 1: isPartial ? "1 partial match" : "1 recording"
        case RecordingSearch.limit...: "The \(results.count) best \(isPartial ? "partial " : "")matches"
        default: "\(results.count) \(isPartial ? "partial matches" : "recordings")"
        }
    }

    private static func advice(_ untranscribed: Int?) -> String {
        switch untranscribed {
        case nil: "Search finds words only in recordings that have a transcript."
        case 0: "Try other words for what was said."
        case 1: "1 recording doesn't have a transcript yet, so search can't find words in it."
        case let count?: "\(count) recordings don't have a transcript yet, so search can't find words in them."
        }
    }
}

extension ServerRecording {
    /// Such as "Yesterday, 9:04 AM".
    /// - Parameter recording: the same one on this iPhone, if it is there.
    func dayAndTime(_ recording: Recording?) -> String {
        guard let start = recording?.startedAt ?? startedAt else { return "Recording \(firstPage), date unknown" }
        return "\(start.dayTitle), \(start.formatted(date: .omitted, time: .shortened))"
    }
}

private struct SearchResultRow: View {
    let result: SearchAnswer.Result
    /// Nil when only the server has it.
    let recording: Recording?

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        if let recording {
            NavigationLink(value: FoundRecording(recording: recording, matches: result.matches)) { label }
        } else {
            label
        }
    }

    private var label: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(result.recording.dayAndTime(recording)).font(.headline)
            let layout = textSize.isAccessibilitySize
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
                : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 10))
            layout {
                if let recording, let match = result.matches.first {
                    let time = recording.time(at: match.startMs)
                    Text(time).font(.subheadline).monospacedDigit().foregroundStyle(.secondary).accessibilityLabel("At \(time)")
                }
                Text(snippet)
            }
            if let word = result.missingWord {
                Text("“\(word)” wasn't found here.").font(.subheadline).foregroundStyle(.secondary)
            }
            if recording == nil {
                Text("This recording isn't on this iPhone.").font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var snippet: AttributedString {
        var snippet = AttributedString(result.snippet)
        for match in result.snippetMatches {
            if let range = Range(match, in: snippet) { snippet[range].markAsMatch() }
        }
        return snippet
    }
}
