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
    /// What somebody corrected, besides the words of the lines. Nil while the server can't correct anything.
    public private(set) var corrections: Corrections?
    /// How often something was changed on the server from here. After each there is something new to `follow()`.
    public private(set) var timesChanged = 0

    /// What the list of recordings should know after a change from here.
    public struct Change: Equatable, Sendable {
        let number: Int
        /// What the recording is called now.
        public let title: String?
    }

    /// Nil before the first. It's another one too when the title only comes afterwards, as it does when another
    /// device had changed that before.
    public var lastChange: Change? { timesChanged == 0 ? nil : Change(number: timesChanged, title: summary?.title) }

    /// What the server calls the recording. It changes when the recording's first page does.
    @ObservationIgnored private var recordingID: ServerRecording.ID?
    /// Set by a change, whose answer is as new as what asking at once would bring.
    @ObservationIgnored private var answered: Answered?

    private struct Answered { let nextIn: Duration? }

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
            let answered = answered
            self.answered = nil
            guard let delay = if let answered { answered.nextIn } else { await fetch() } else { return }
            try? await Task.sleep(for: delay)
        }
    }

    /// Writes other words in lines.
    /// - Returns: where else the words are wrong that were corrected in a single line.
    func correct(_ lines: [CorrectedLine]) async throws -> SameWords? {
        try await change { try await $0.correct(lines, in: $1) }
    }

    /// - Parameter title: nil for the one the server's model wrote.
    /// - Parameter was: the title that somebody gave it before. Nil if nobody did.
    func entitle(_ title: String?, was: String?) async throws {
        _ = try await change { try await $0.entitle($1, title, was: was) }
    }

    func remove(_ correction: Corrections.Unplaced) async throws {
        _ = try await change { try await $0.removeCorrection(correction.id, from: $1) }
    }

    /// Changes something about this recording on the server, and shows what it has then.
    private func change(
        _ request: @Sendable (ServerClient, ServerRecording.ID) async throws -> CorrectionAnswer
    ) async throws -> SameWords? {
        let key = key, serverID = connection.serverID, known = recordingID
        do {
            let answer = try await connection.perform { client in
                let id = if let known { known } else {
                    try await client.transcript(
                        pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
                    ).recording.id
                }
                return try await request(client, id)
            }
            guard connection.serverID == serverID else { return nil }
            timesChanged += 1
            answered = Answered(nextIn: await take(answer.opened, from: serverID))
            return answer.sameWords
        } catch let error as ServerError where error.saysItChanged {
            // On another device, or it was transcribed again. What is there now has to be seen before the next try.
            timesChanged += 1
            answered = Answered(nextIn: await fetch())
            throw error
        }
    }

    /// - Returns: when to ask again, or nil when that would change nothing.
    private func fetch() async -> Duration? {
        let key = key, serverID = connection.serverID, timesChanged = timesChanged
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
        // They may also have corrected something, and the answer can be from before that.
        guard connection.serverID == serverID, self.timesChanged == timesChanged else { return retryDelay }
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

    /// Shows and keeps what the server has now.
    /// - Returns: when to ask again, or nil when that would change nothing.
    private func take(_ answer: TranscriptAnswer, from serverID: String?) async -> Duration? {
        recordingID = answer.recording.id
        switch answer.transcript.status {
        case .ready:
            guard let serverID else { return nil }
            let entry = TranscriptCache.Entry(
                serverID: serverID, lastPage: answer.recording.lastPage, transcript: answer.transcript,
                summary: summary(from: answer), corrections: answer.corrections
            )
            show(entry)
            // Without a saved copy the transcript is only missing the next time the server is away.
            try? await cache.save(entry, for: key)
            if isMissingTheEnd { return retryDelay }
            return answer.summary?.isBeingWritten == true ? summaryDelay : nil
        case .failed:
            showUnlessReady(.failed)
            return nil
        case .none, .queued, .running:
            showUnlessReady(.notReady)
            return retryDelay
        }
    }

    private func summary(from answer: TranscriptAnswer) -> Summary? {
        guard let new = answer.summary else {
            // A title that somebody gave stays when the server has no model any more.
            return answer.recording.title.map { Summary(status: .ready, title: $0, summary: nil, actionItems: []) }
        }
        // Until a new one is written, the one before it still tells what the recording is about.
        guard new.isBeingWritten, new.summary == nil, let summary else { return new }
        return Summary(status: summary.status, title: new.title ?? summary.title, summary: summary.summary, actionItems: summary.actionItems)
    }

    private func show(_ entry: TranscriptCache.Entry) {
        // Unchanged words are left alone, so the page isn't drawn again while someone reads it.
        if state != .ready(entry.transcript) { state = .ready(entry.transcript) }
        if summary != entry.summary { summary = entry.summary }
        if corrections != entry.corrections { corrections = entry.corrections }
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

extension Summary {
    fileprivate var isBeingWritten: Bool { status == .queued || status == .running }
}

extension ServerError {
    /// The server has something else by now than what was to be changed.
    public var saysItChanged: Bool {
        switch self {
        case .notFound, .refused(status: 409, _, _): true
        default: false
        }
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
