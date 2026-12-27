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

    /// The server's own name for the recording, once it has answered.
    private var recordingID: ServerRecording.ID?
    /// How many times something was said about the speakers. An answer that was asked for before the last
    /// of them would bring the old names back.
    private var changes = 0
    private let key: RecordingKey
    private let lastPage: Int
    private let connection: ServerConnection
    private let cache: TranscriptCache
    private let retryDelay: Duration
    private let laterDelay: Duration

    /// - Parameter lastPage: the last page this iPhone has of the recording.
    /// - Parameter laterDelay: for what follows the words, their speakers and summary. Longer than
    ///   `retryDelay`, because each takes minutes and every answer brings the whole transcript again.
    public init(
        of key: RecordingKey, lastPage: Int, connection: ServerConnection, cache: TranscriptCache,
        retryDelay: Duration = .seconds(5), laterDelay: Duration = .seconds(30)
    ) {
        self.key = key
        self.lastPage = lastPage
        self.connection = connection
        self.cache = cache
        self.retryDelay = retryDelay
        self.laterDelay = laterDelay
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
        let key = key, serverID = connection.serverID, changes = changes
        let answer = try await connection.perform { client in
            // Looked up each time, because the server's id for a recording changes when its first page does.
            let recording = try await client.transcript(
                pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
            ).recording
            return try await client.transcribeAgain(recordingID: recording.id)
        }
        guard connection.serverID == serverID else { return }
        // Without this answer, the `follow()` that comes next says that a new transcript is on its way.
        if self.changes == changes { _ = await take(answer, from: serverID) }
        timesAskedAgain += 1
    }

    /// - Returns: when to ask again, or nil when that would change nothing.
    private func fetch() async -> Duration? {
        let key = key, serverID = connection.serverID, changes = changes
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
        guard connection.serverID == serverID, self.changes == changes else { return retryDelay }
        do {
            return try await take(result.get(), from: serverID)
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
        recordingID = answer.recording.id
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
            return isBeingWritten || answer.transcript.speakersStatus == .queued ? laterDelay : nil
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

    // MARK: - Speakers

    /// Says who a speaker is, in this recording. The server also uses the name where it hears the voice again.
    public func name(_ speaker: Transcript.Speaker, _ name: String) async throws {
        let key = key, recordingID = recordingID
        try await change {
            let id = if let recordingID {
                recordingID
            } else {
                // The words may only have come from the cache so far.
                try await $0.transcript(
                    pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
                ).recording.id
            }
            return try await $0.nameSpeaker(speaker.number, in: id, name)
        } show: { answer, serverID in
            _ = await take(answer, from: serverID)
        }
    }

    /// Changes somebody's name in every recording.
    public func rename(_ person: Person, _ name: String) async throws {
        try await change { try await $0.renamePerson(person.id, name) } show: { await replace(person, with: $0, from: $1) }
    }

    /// Has the server forget somebody's name and voice. What they said stays.
    public func remove(_ person: Person) async throws {
        try await change { try await $0.removePerson(person.id) } show: { await replace(person, with: nil, from: $1) }
    }

    /// - Parameter show: puts what the server did on the page, before this returns.
    private func change<Answer: Sendable>(
        _ request: @Sendable (ServerClient) async throws -> Answer, show: (Answer, String) async -> Void
    ) async throws {
        let serverID = connection.serverID
        let answer: Answer
        do {
            answer = try await connection.perform(request)
        } catch ServerError.notFound {
            // Somebody was removed on another device, or the recording was labeled again.
            _ = await fetch()
            throw ServerError.notFound
        }
        guard let serverID, connection.serverID == serverID else { return }
        changes += 1
        await show(answer, serverID)
    }

    private func replace(_ person: Person, with new: Person?, from serverID: String) async {
        if case .ready(let transcript) = state { state = .ready(transcript.replacing(person.id, with: new)) }
        await cache.replace(person.id, with: new, from: serverID)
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
