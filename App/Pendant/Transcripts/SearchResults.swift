import PendantKit
import ServerKit
import SwiftUI

/// A recording opened from a search, at the best place the search found in it.
struct FoundRecording: Hashable {
    let recording: Recording
    let matches: [SearchAnswer.Match]
}

/// Finds what was said, in every recording the server has a transcript of.
struct SearchView: View {
    @Environment(ServerConnection.self) private var server
    @Environment(Navigation.self) private var navigation
    @State private var search = RecordingSearch()

    var body: some View {
        NavigationStack {
            List {
                if server.isPaired, !search.query.isEmpty { SearchResults(search: search) }
            }
            .overlay {
                switch server.state {
                case .paired:
                    if search.query.isEmpty {
                        ContentUnavailableView(
                            "Find what was said", systemImage: "magnifyingglass",
                            description: Text("Search looks through the words in your transcripts.")
                        )
                    }
                case .notPaired:
                    needsServer("Your server turns recordings into words, and search looks through them. Connect to one in Settings.")
                case .refused: needsServer(ServerError.deviceRefused.localizedDescription)
                case .unreadable: needsServer("The saved connection can't be read right now.")
                }
            }
            .searchScreen("Search")
            .navigationDestination(for: FoundRecording.self) { RecordingView(recording: $0.recording, matches: $0.matches) }
        }
        .modifier(RecordingSearchField(search: search))
    }

    private func needsServer(_ reason: String) -> some View {
        ContentUnavailableView {
            Label("Search needs your server", systemImage: "magnifyingglass")
        } description: {
            Text(reason)
        } actions: {
            Button("Open Settings", action: navigation.openSettings).filledButton()
        }
    }
}

private struct RecordingSearchField: ViewModifier {
    @Bindable var search: RecordingSearch

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server

    func body(content: Content) -> some View {
        content
            // On a view behind the page, because adding the field to the page itself would make it
            // a new page, and close whatever was opened from it.
            .background {
                if server.isPaired { Color.clear.searchable(text: $search.text, prompt: "Search recordings") }
            }
            // What one server found says nothing about another.
            .onChange(of: server.isPaired ? server.serverID : nil) { search.text = "" }
            .task(id: search.query) {
                await search.run(on: server, recordings: { Set(model.recordings.filter { $0.duration > 0 }.map(\.key)) })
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
        switch search.state {
        case .searching:
            ProgressView("Searching").frame(maxWidth: .infinity).listRowBackground(Color.clear)
        case .found(let results):
            let recordings = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
            Section {
                ForEach(results, id: \.recording.id) { result in
                    SearchResultRow(result: result, recording: recordings[result.recording.key])
                }
            } header: {
                SectionTitle(search.isUpToDate ? Self.count(results.count) : "Searching")
            }
        case .nothing(let query, let untranscribed):
            ContentUnavailableView(
                "No results for “\(query)”", systemImage: "magnifyingglass", description: Text(Self.advice(untranscribed))
            )
            .listRowBackground(Color.clear)
        case .failed(let error):
            ServerProblem(error: error, title: "Can't search").listRowBackground(Color.clear)
        }
    }

    private static func count(_ count: Int) -> String {
        switch count {
        case 1: "1 recording"
        case RecordingSearch.limit...: "The \(count) best matches"
        default: "\(count) recordings"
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
            Text(title).font(.headline)
            let layout = textSize.isAccessibilitySize
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
                : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 10))
            layout {
                if recording != nil, let match = result.matches.first {
                    let time = RecordingPlayer.text(
                        for: Double(match.startMs) / 1000, showsHours: result.recording.durationMs >= 3_600_000
                    )
                    Text(time).font(.subheadline).monospacedDigit().foregroundStyle(.secondary).accessibilityLabel("At \(time)")
                }
                Text(snippet)
            }
            if recording == nil {
                Text("This recording isn't on this iPhone.").font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var title: String {
        guard let start = recording?.startedAt ?? result.recording.startedAt else {
            return "Recording \(result.recording.firstPage), date unknown"
        }
        return "\(start.dayTitle), \(start.formatted(date: .omitted, time: .shortened))"
    }

    private var snippet: AttributedString {
        var snippet = AttributedString(result.snippet)
        for match in result.snippetMatches {
            if let range = Range(match, in: snippet) { snippet[range].markAsMatch() }
        }
        return snippet
    }
}
