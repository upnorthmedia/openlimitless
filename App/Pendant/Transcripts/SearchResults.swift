import PendantKit
import ServerKit
import SwiftUI

/// A recording opened from a search, at the first place the words were said.
struct FoundRecording: Hashable {
    let recording: Recording
    let matches: [SearchAnswer.Match]
}

extension View {
    /// A search field while there is a server to search, and none without one.
    func searchesRecordings(_ search: RecordingSearch) -> some View { modifier(RecordingSearchField(search: search)) }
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

/// What a search found, as sections of Home's list.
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
                Text(search.isUpToDate ? Self.count(results.count) : "Searching")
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
        case 0: "Search finds whole words. Try another one."
        case 1: "1 recording doesn't have a transcript yet, so search can't find words in it."
        case let count?: "\(count) recordings don't have a transcript yet, so search can't find words in them."
        }
    }
}

private struct SearchResultRow: View {
    let result: SearchAnswer.Result
    /// Nil when only the server has it.
    let recording: Recording?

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
            Text(snippet)
            Group {
                if recording == nil {
                    Text("This recording isn't on this iPhone.")
                } else if let match = result.matches.first {
                    let seconds = Double(match.startMs) / 1000
                    Text("At \(RecordingPlayer.text(for: seconds, showsHours: result.recording.durationMs >= 3_600_000))")
                        .monospacedDigit()
                }
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }

    private var title: String {
        guard let start = recording?.startedAt ?? result.recording.startedAt else {
            return "Recording \(result.recording.firstPage), date unknown"
        }
        return "\(HomeView.dayTitle(start)), \(start.formatted(date: .omitted, time: .shortened))"
    }

    private var snippet: AttributedString {
        let found = Set(result.matches.map { Self.bare($0.text) })
        var snippet = AttributedString()
        for (index, word) in result.snippet.split(separator: " ").enumerated() {
            if index > 0 { snippet += AttributedString(" ") }
            var part = AttributedString(word)
            if found.contains(Self.bare(word)) { part.markAsMatch() }
            snippet += part
        }
        return snippet
    }

    private static func bare(_ word: some StringProtocol) -> String {
        word.trimmingCharacters(in: .punctuationCharacters).lowercased()
    }
}
