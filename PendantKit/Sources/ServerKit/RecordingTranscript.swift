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
    /// What was written about the transcript in `state`. Nil until then, and while nobody has chosen a model.
    public private(set) var summary: Summary?
    /// How often the server took a request to transcribe the recording again. After each there is a
    /// new transcript to `follow()`.
    public private(set) var timesAskedAgain = 0
    public private(set) var isAskingAgain = false

    private let key: RecordingKey
    private let lastPage: Int
    private let connection: ServerConnection
    private let cache: TranscriptCache
    private let retryDelay: Duration
    private let summaryDelay: Duration

    /// - Parameter lastPage: the last page this iPhone has of the recording.
    /// - Parameter summaryDelay: longer than `retryDelay`, because a slow model takes minutes and each
    ///   answer brings the whole transcript again.
    public init(
        of key: RecordingKey, lastPage: Int, connection: ServerConnection, cache: TranscriptCache,
        retryDelay: Duration = .seconds(5), summaryDelay: Duration = .seconds(30)
    ) {
        self.key = key
        self.lastPage = lastPage
        self.connection = connection
        self.cache = cache
        self.retryDelay = retryDelay
        self.summaryDelay = summaryDelay
    }

    /// Returns once there is nothing more to wait for, or when the task is cancelled.
    public func follow() async {
        if state == .loading, let serverID = connection.serverID, let entry = await cache.entry(for: key, from: serverID),
           connection.serverID == serverID { show(entry) }
        while !Task.isCancelled {
            guard let delay = await fetch() else { return }
            try? await Task.sleep(for: delay)
        }
    }

    /// Asks the server for a new transcript. The one it has stays until the new one is ready.
    public func askAgain() async throws {
        guard !isAskingAgain else { return }
        isAskingAgain = true
        defer { isAskingAgain = false }
        let key = key, serverID = connection.serverID
        let answer = try await connection.perform { client in
            // Looked up each time, because the server's id for a recording changes when its first page does.
            let recording = try await client.transcript(
                pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
            ).recording
            return try await client.transcribeAgain(recordingID: recording.id)
        }
        guard connection.serverID == serverID else { return }
        _ = await take(answer, from: serverID)
        timesAskedAgain += 1
    }

    /// - Returns: when to ask again, or nil when that would change nothing.
    private func fetch() async -> Duration? {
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
        guard connection.serverID == serverID else { return retryDelay }
        do {
            return await take(try result.get(), from: serverID)
        } catch ServerError.notFound {
            showUnlessReady(.notReady)
            return retryDelay
        } catch ServerError.notPaired {
            // Reached when the server refused this iPhone earlier. The screen is hidden without a server.
            showUnlessReady(.unavailable(.deviceRefused))
            return nil
        } catch let error as ServerError {
            showUnlessReady(.unavailable(error))
            return error == .deviceRefused ? nil : retryDelay
        } catch {
            return nil
        }
    }

    /// - Returns: when to ask again, or nil when that would change nothing.
    private func take(_ answer: TranscriptAnswer, from serverID: String?) async -> Duration? {
        switch answer.transcript.status {
        case .ready:
            guard let serverID else { return nil }
            let isBeingWritten = [.queued, .running].contains(answer.summary?.status)
            let entry = TranscriptCache.Entry(
                serverID: serverID, lastPage: answer.recording.lastPage, transcript: answer.transcript,
                // Until a new one is written, the one before it still tells what the recording is about.
                summary: isBeingWritten && summary?.status == .ready ? summary : answer.summary
            )
            show(entry)
            // Without a saved copy the transcript is only missing the next time the server is away.
            try? await cache.save(entry, for: key)
            if isMissingTheEnd || answer.transcript.isBeingReplaced { return retryDelay }
            return isBeingWritten ? summaryDelay : nil
        case .failed:
            showUnlessReady(.failed)
            return nil
        case .none, .queued, .running:
            showUnlessReady(.notReady)
            return retryDelay
        }
    }

    private func show(_ entry: TranscriptCache.Entry) {
        // Unchanged words are left alone, so the page isn't drawn again while someone reads it.
        if state != .ready(entry.transcript) { state = .ready(entry.transcript) }
        if summary != entry.summary { summary = entry.summary }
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
