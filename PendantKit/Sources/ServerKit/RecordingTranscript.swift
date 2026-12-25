import Foundation
import Observation

/// One recording's transcript: from the cache at once, then from the server until it is final.
@MainActor @Observable
public final class RecordingTranscript {
    public enum State: Equatable {
        case loading
        case ready(Transcript)
        /// Queued, being made, or the server doesn't have the recording yet.
        case notReady
        /// The server tried and gave up.
        case failed
        case unavailable(ServerError)
    }

    public private(set) var state = State.loading
    /// The recording has grown since the transcript in `state` was made.
    public private(set) var isMissingTheEnd = false

    private let key: RecordingKey
    private let lastPage: Int
    private let connection: ServerConnection
    private let cache: TranscriptCache
    private let retryDelay: Duration

    /// - Parameter lastPage: the last page this iPhone has of the recording.
    public init(
        of key: RecordingKey, lastPage: Int, connection: ServerConnection, cache: TranscriptCache, retryDelay: Duration = .seconds(5)
    ) {
        self.key = key
        self.lastPage = lastPage
        self.connection = connection
        self.cache = cache
        self.retryDelay = retryDelay
    }

    /// Returns once there is nothing more to wait for, or when the task is cancelled.
    public func follow() async {
        if let serverID = connection.serverID, let entry = await cache.entry(for: key, from: serverID),
           connection.serverID == serverID { show(entry) }
        while !Task.isCancelled {
            guard await !fetch() else { return }
            try? await Task.sleep(for: retryDelay)
        }
    }

    /// - Returns: whether asking again would change nothing.
    private func fetch() async -> Bool {
        let key = key, serverID = connection.serverID
        let result: Result<TranscriptAnswer, any Error>
        do {
            result = .success(try await connection.perform {
                try await $0.transcript(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage)
            })
        } catch {
            result = .failure(error)
        }
        // While the answer was on its way, the person may have connected to another server. One
        // server's words must not be shown or kept as another's.
        guard connection.serverID == serverID else { return false }
        do {
            let answer = try result.get()
            switch answer.transcript.status {
            case .ready:
                guard let serverID else { return true }
                let entry = TranscriptCache.Entry(
                    serverID: serverID, lastPage: answer.recording.lastPage, transcript: answer.transcript
                )
                show(entry)
                // Without a saved copy the transcript is only missing the next time the server is away.
                try? await cache.save(entry, for: key)
                return !isMissingTheEnd
            case .failed:
                showUnlessReady(.failed)
                return true
            case .none, .queued, .running:
                showUnlessReady(.notReady)
                return false
            }
        } catch ServerError.notFound {
            showUnlessReady(.notReady)
            return false
        } catch ServerError.notPaired {
            // Reached when the server refused this iPhone earlier. The screen is hidden without a server.
            showUnlessReady(.unavailable(.deviceRefused))
            return true
        } catch let error as ServerError {
            showUnlessReady(.unavailable(error))
            return error == .deviceRefused
        } catch {
            return true
        }
    }

    private func show(_ entry: TranscriptCache.Entry) {
        // Unchanged words are left alone, so the page isn't drawn again while someone reads it.
        if state != .ready(entry.transcript) { state = .ready(entry.transcript) }
        isMissingTheEnd = entry.lastPage < lastPage
    }

    /// Words already on screen are worth more than news about the server.
    private func showUnlessReady(_ news: State) {
        if case .ready = state { return }
        if state != news { state = news }
    }
}

extension ServerConnection {
    /// The server this iPhone is, or was last, accepted by.
    public var serverID: String? {
        switch state {
        case .paired(let pairing), .refused(let pairing): pairing.server.id
        case .notPaired, .unreadable: nil
        }
    }
}
