import Foundation
import Observation

/// The words the server should know, such as names, as the server has them now.
@MainActor @Observable
public final class WordList {
    public enum State: Equatable {
        case loading
        case ready([String])
        case unavailable(ServerError)
    }

    /// The most the server takes: words in a list, and Unicode code points in a word.
    public nonisolated static let maximumWords = 40
    public nonisolated static let maximumLength = 50

    public var state: State {
        if let known { .ready(known.filter { !removing.contains($0) }) } else if let problem { .unavailable(problem) } else { .loading }
    }

    /// The list as the server last gave it.
    private var known: [String]?
    /// Why there is none.
    private var problem: ServerError?
    /// Words that are off the screen already, while the server is still being told.
    private var removing: Set<String> = []
    @ObservationIgnored private var changes: Task<Void, Never>?
    @ObservationIgnored private var changesLeft = 0

    private let connection: ServerConnection
    private let retryDelay: Duration

    public init(connection: ServerConnection, retryDelay: Duration = .seconds(5)) {
        self.connection = connection
        self.retryDelay = retryDelay
    }

    /// As the server keeps it: on one line, without spaces around it.
    public static func tidied(_ word: String) -> String {
        word.components(separatedBy: .controlCharacters).joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Reads the list, and keeps trying while the server is away. Returns when trying again would change nothing.
    public func load() async {
        while !Task.isCancelled {
            let serverID = connection.serverID
            do {
                let words = try await connection.perform { try await $0.vocabulary() }.words
                // This answer can be older than a change that is being saved, which brings the list itself.
                if connection.serverID == serverID, changesLeft == 0 { known = words }
                return
            } catch let error as ServerError {
                problem = error
                guard error != .notFound, error != .deviceRefused, error != .notPaired else { return }
            } catch {
                return
            }
            try? await Task.sleep(for: retryDelay)
        }
    }

    /// Puts a word at the end of the list. A list that is full stays as it is.
    /// - Returns: whether the word is in the server's list now.
    public func add(_ word: String) async throws -> Bool {
        let word = Self.tidied(word)
        return try await change { $0.contains(word) || $0.count >= Self.maximumWords ? $0 : $0 + [word] }.contains(word)
    }

    /// Takes the word off the screen at once, and puts it back if the server didn't take it off.
    public func remove(_ word: String) async throws {
        removing.insert(word)
        defer { removing.remove(word) }
        _ = try await change { $0.filter { $0 != word } }
    }

    /// Goes on when nobody waits for it any more, such as when the page closes.
    private func change(_ change: @escaping @Sendable ([String]) -> [String]) async throws -> [String] {
        // The server takes only whole lists, so of two changes at once one would undo the other.
        let earlier = changes, serverID = connection.serverID
        let saving = Task {
            await earlier?.value
            return try await save(change, on: serverID)
        }
        changesLeft += 1
        changes = Task {
            _ = await saving.result
            changesLeft -= 1
        }
        return try await saving.value
    }

    /// Changes the list the server has now. The one on screen may lack a word that was added on the
    /// server meanwhile, and saving that list would lose the word.
    private func save(_ change: @Sendable ([String]) -> [String], on serverID: String?) async throws -> [String] {
        guard connection.serverID == serverID else { throw CancellationError() }
        // Both requests go through one `perform`, so one server's words can't end up on another.
        let words = try await connection.perform { client in
            let words = try await client.vocabulary().words
            let changed = change(words)
            return changed == words ? words : try await client.replaceVocabulary(with: changed).words
        }
        guard connection.serverID == serverID else { throw CancellationError() }
        known = words
        return words
    }
}
