import Foundation
import Observation

/// Finds recordings by what was said in them while someone types.
@MainActor @Observable
public final class RecordingSearch {
    public enum State {
        case searching
        /// All of them lack one word if any does.
        case found([SearchAnswer.Result])
        /// - Parameter untranscribed: how many recordings couldn't be searched, if that is known.
        case nothing(query: String, untranscribed: Int?)
        case failed(ServerError)
    }

    /// The most results the server gives.
    public static let limit = 100

    public var text = ""
    public private(set) var state = State.searching
    /// False while `state` still answers the words typed before.
    public private(set) var isUpToDate = false
    /// Whether the server can also answer `query` as a question.
    public private(set) var canAsk = false

    private let typingPause: Duration
    private let retryDelay: Duration

    public init(typingPause: Duration = .milliseconds(300), retryDelay: Duration = .seconds(5)) {
        self.typingPause = typingPause
        self.retryDelay = retryDelay
    }

    /// What is searched for: empty until something other than spaces is typed.
    public var query: String {
        // The server takes at most 500 code points, and one of Swift's characters can be several.
        String(text.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(500))
    }

    /// Where the words are in one recording now. Nil while nothing says so.
    public func matches(in key: RecordingKey) -> [SearchAnswer.Match]? {
        switch state {
        case .found(let results): results.first { $0.recording.key == key }?.matches ?? []
        case .nothing: []
        case .searching, .failed: nil
        }
    }

    /// Searches for `query`, and keeps trying while the server can't be reached. Cancel it, and start it again, when
    /// the query changes or somebody corrects what was said.
    /// - Parameter recordings: the ones on this iPhone that could have a transcript, asked for once
    ///   they are needed, because a sync can add some meanwhile.
    public func run(on connection: ServerConnection, recordings: () -> Set<RecordingKey>) async {
        let query = query
        isUpToDate = false
        guard !query.isEmpty else {
            state = .searching
            canAsk = false
            return
        }
        do {
            try await Task.sleep(for: typingPause)
            while true {
                let found = await outcome(of: query, on: connection, recordings: recordings)
                try Task.checkCancellation()
                state = found
                isUpToDate = true
                guard case .failed(.notReachable) = found else { return }
                try await Task.sleep(for: retryDelay)
            }
        } catch {} // Cancelled: another search has taken over.
    }

    private func outcome(of query: String, on connection: ServerConnection, recordings: () -> Set<RecordingKey>) async -> State {
        do {
            let answer = try await connection.perform { try await $0.search(query, limit: Self.limit) }
            canAsk = answer.canAsk ?? false
            let results = answer.results.isEmpty ? answer.partialResults ?? [] : answer.results
            if !results.isEmpty { return .found(results) }
            let known = try? await connection.allRecordings()
            let transcribed = known.map { Set($0.filter { $0.transcriptStatus == .ready }.map(\.key)) }
            return .nothing(query: query, untranscribed: transcribed.map { recordings().subtracting($0).count })
        } catch let error as ServerError {
            canAsk = false
            return .failed(error)
        } catch {
            return .searching
        }
    }
}

extension ServerConnection {
    /// Everything the server has, newest first.
    func allRecordings() async throws -> [ServerRecording] {
        var recordings: [ServerRecording] = []
        var before: String?
        repeat {
            let page = before
            let answer = try await perform { try await $0.recordings(before: page, limit: 100) }
            recordings += answer.recordings
            before = answer.nextBefore
        } while before != nil
        return recordings
    }
}
