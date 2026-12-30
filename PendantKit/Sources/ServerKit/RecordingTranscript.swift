import Foundation
import Observation
import PendantKit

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

    public var state: State { isOutdated ? .notReady : news }
    /// The recording has grown since the transcript in `state` was made.
    public var isMissingTheEnd: Bool { !isOutdated && madeThrough.map { $0 < lastPage } == true }
    /// What was written about the transcript in `state`. Nil until then, and while nobody has chosen a model.
    public var summary: Summary? { isOutdated ? nil : written }
    /// What somebody corrected, besides the words of the lines. Nil while the server can't correct anything.
    public var corrections: Corrections? { isOutdated ? nil : corrected }
    /// The words are also from pages that were deleted since. They stay away until the server has made others.
    public var isOutdated: Bool { madeThrough.map { key.isDeleted(hidden(), through: $0) } == true }

    /// The last page of what the words in `state` were made from. Nil without any. When it gets less, the
    /// speakers were numbered anew, for a recording that has lost its end.
    public var saidThrough: Int? { isOutdated ? nil : madeThrough }

    private var news = State.loading
    /// The last page of what the transcript in `news` was made from. Nil without one.
    private var madeThrough: Int?
    private var written: Summary?
    private var corrected: Corrections?
    /// How often something was corrected from here. After each there is something new to `follow()`.
    public private(set) var timesCorrected = 0
    /// How often the server took a request to transcribe the recording again. After each there is a
    /// new transcript to `follow()`.
    public private(set) var timesAskedAgain = 0
    public private(set) var isAskingAgain = false

    /// What the list of recordings should know after a correction from here.
    public struct Change: Equatable, Sendable {
        let number: Int
        /// What the recording is called now.
        public let title: String?
        /// The last page of what the words were made from.
        public let lastPage: Int
    }

    /// Nil before the first. It's another one too when the title only comes afterwards, as it does when another
    /// device had changed that before.
    public var lastChange: Change? {
        timesCorrected == 0 ? nil : Change(number: timesCorrected, title: summary?.title, lastPage: madeThrough ?? lastPage)
    }

    /// Set by a correction, whose answer is as new as what asking at once would bring.
    @ObservationIgnored private var answered: Answered?

    private struct Answered { let nextIn: Duration? }

    /// The server's own name for the recording that the words in `state` are from, once it has answered. A
    /// recording that loses its end gets another one, so what is asked for with this never lands on what is left.
    private var recordingID: ServerRecording.ID?
    /// How many times something was changed on the server from here. An answer that was asked for before the
    /// last of them would bring back what was there first.
    private var changes = 0
    private let key: RecordingKey
    private let lastPage: Int
    private let connection: ServerConnection
    private let cache: TranscriptCache
    private let summaries: RecordingSummaries?
    private let hidden: @MainActor () -> DeletedPages
    private let retryDelay: Duration
    private let laterDelay: Duration

    /// - Parameter lastPage: the last page this iPhone has of the recording.
    /// - Parameter summaries: what the list of recordings says, which has the same names.
    /// - Parameter hidden: what is deleted, each time it is asked.
    /// - Parameter laterDelay: for what follows the words, their speakers and summary. Longer than
    ///   `retryDelay`, because each takes minutes and every answer brings the whole transcript again.
    public init(
        of key: RecordingKey, lastPage: Int, connection: ServerConnection, cache: TranscriptCache, summaries: RecordingSummaries? = nil,
        hidden: @escaping @MainActor () -> DeletedPages, retryDelay: Duration = .seconds(5), laterDelay: Duration = .seconds(30)
    ) {
        self.key = key
        self.lastPage = lastPage
        self.connection = connection
        self.cache = cache
        self.summaries = summaries
        self.hidden = hidden
        self.retryDelay = retryDelay
        self.laterDelay = laterDelay
    }

    /// Returns once there is nothing more to wait for, or when the task is cancelled.
    public func follow() async {
        if news == .loading, let serverID = connection.serverID, let entry = await cache.entry(for: key, from: serverID),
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
        try await correct { try await $0.correct(lines, in: $1) } opened: { $0.opened }?.sameWords
    }

    /// - Parameter title: nil for the one the server's model wrote.
    /// - Parameter was: the title that somebody gave it before. Nil if nobody did.
    func entitle(_ title: String?, was: String?) async throws {
        _ = try await correct { try await $0.entitle($1, title, was: was) } opened: { $0.opened }
    }

    func remove(_ correction: Corrections.Unplaced) async throws {
        _ = try await correct { try await $0.removeCorrection(correction.id, from: $1) } opened: { $0.opened }
    }

    /// Changes something about this recording on the server, and shows what it has then. What is changed was read
    /// here, so it can tell of every page the words are from, and none of it may be written to fewer.
    /// - Returns: nil when this iPhone has left that server since.
    private func correct<Answer: Sendable>(
        _ request: @Sendable (ServerClient, ServerRecording.ID) async throws -> Answer, opened: (Answer) -> TranscriptAnswer
    ) async throws -> Answer? {
        guard let saidThrough else { throw ServerError.notFound }
        let key = key, serverID = connection.serverID, known = recordingID, changes = changes
        do {
            let answer = try await connection.perform { client in
                if let known { return try await request(client, known) }
                // The words may only have come from the cache so far.
                let recording = try await client.transcript(
                    pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
                ).recording
                guard recording.lastPage >= saidThrough else { throw ServerError.notFound }
                return try await request(client, recording.id)
            }
            guard connection.serverID == serverID else { return nil }
            timesCorrected += 1
            answered = Answered(nextIn: await take(opened(answer), askedAfter: changes, from: serverID))
            return answer
        } catch let error as ServerError where error.saysItChanged {
            // On another device, or it was transcribed again. What is there now has to be seen before the next try.
            timesCorrected += 1
            self.changes += 1
            answered = Answered(nextIn: await fetch())
            throw error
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
        let isLatest = self.changes == changes
        self.changes += 1
        // Without this answer, the `follow()` that comes next says that a new transcript is on its way.
        if isLatest { _ = await take(answer, from: serverID) }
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

    /// Shows what the server had after a change from here.
    /// - Parameter known: `changes` when it was asked. After another change since then this answer can be from
    ///   before that one, and what the server has now says both.
    /// - Returns: when to ask again, or nil when that would change nothing.
    private func take(_ answer: TranscriptAnswer, askedAfter known: Int, from serverID: String?) async -> Duration? {
        let isLatest = changes == known
        changes += 1
        return isLatest ? await take(answer, from: serverID) : await fetch()
    }

    /// Shows and keeps what the server has now.
    /// - Returns: when to ask again, or nil when that would change nothing.
    private func take(_ answer: TranscriptAnswer, from serverID: String?) async -> Duration? {
        // Without words of its own, a shorter recording leaves those on screen that are from the one before it.
        if answer.transcript.status == .ready || madeThrough.map({ $0 <= answer.recording.lastPage }) ?? true {
            recordingID = answer.recording.id
        }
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
            if isOutdated || isMissingTheEnd || answer.transcript.isBeingReplaced { return retryDelay }
            return answer.summary?.isBeingWritten == true || answer.transcript.speakersStatus == .queued ? laterDelay : nil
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
            return answer.recording.title.map { Summary(status: .ready, title: $0, summary: nil, actionItems: [], chapters: nil) }
        }
        // Until a new one is written, the one before it still tells what the recording is about. One that is about
        // more pages than are left now can tell what somebody deleted elsewhere.
        guard new.isBeingWritten, new.summary == nil, let summary, let madeThrough, madeThrough <= answer.recording.lastPage
        else { return new }
        return Summary(
            status: summary.status, title: new.title ?? summary.title, summary: summary.summary,
            actionItems: summary.actionItems, chapters: summary.chapters
        )
    }

    private func show(_ entry: TranscriptCache.Entry) {
        // Unchanged words are left alone, so the page isn't drawn again while someone reads it.
        if news != .ready(entry.transcript) { news = .ready(entry.transcript) }
        if written != entry.summary { written = entry.summary }
        if corrected != entry.corrections { corrected = entry.corrections }
        if madeThrough != entry.lastPage { madeThrough = entry.lastPage }
    }

    /// Words already on screen are worth more than news about the server.
    private func showUnlessReady(_ state: State) {
        if case .ready = news { return }
        if news != state { news = state }
    }

    // MARK: - Speakers

    /// Says who a speaker is, in this recording. The server also uses the name where it hears the voice again.
    public func name(_ speaker: Transcript.Speaker, _ name: String) async throws {
        // Its number means somebody else in what is left of the recording.
        guard let saidThrough else { throw ServerError.notFound }
        let key = key, recordingID = recordingID, changes = changes
        try await change {
            if let recordingID { return try await $0.nameSpeaker(speaker.number, in: recordingID, name) }
            // The words may only have come from the cache so far.
            let recording = try await $0.transcript(
                pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage
            ).recording
            guard recording.lastPage >= saidThrough else { throw ServerError.notFound }
            return try await $0.nameSpeaker(speaker.number, in: recording.id, name)
        } show: { answer, serverID in
            _ = await take(answer, askedAfter: changes, from: serverID)
            await left(speaker, in: answer.transcript)
        }
    }

    /// Says who said some lines of one turn. That stays when the recording is labeled again, and no other line changes.
    /// - Parameters:
    ///   - speaker: who was thought to say them. Nil when nobody could tell.
    ///   - name: nil takes the name off them and gives no other.
    public func name(_ lines: [SeenLine], of speaker: Transcript.Speaker?, _ name: String?) async throws {
        let answer = try await correct { try await $0.nameLines(lines, in: $1, name) } opened: { $0 }
        if let answer { await left(speaker, in: answer.transcript) }
    }

    /// Tells the list of recordings who may be gone from this one.
    private func left(_ speaker: Transcript.Speaker?, in transcript: Transcript) async {
        // Who it was thought to be can still be another of its speakers.
        let isStillHeard = transcript.speakers?.contains { $0.person?.id == speaker?.person?.id } == true
        await summaries?.peopleChanged(without: isStillHeard ? nil : speaker?.person?.name, in: key)
    }

    /// Changes somebody's name in every recording.
    public func rename(_ person: Person, _ name: String) async throws {
        try await change { try await $0.renamePerson(person.id, name) } show: {
            changes += 1
            await replace(person, with: $0, from: $1)
        }
    }

    /// Has the server forget somebody's name and voice. What they said stays.
    public func remove(_ person: Person) async throws {
        try await change { try await $0.removePerson(person.id) } show: {
            changes += 1
            await replace(person, with: nil, from: $1)
            // Single lines that were given to them are nobody's now, not those of a speaker with a number.
            if case .ready(let transcript) = news, transcript.linesNamed == true { _ = await fetch() }
        }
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
        await show(answer, serverID)
    }

    private func replace(_ person: Person, with new: Person?, from serverID: String) async {
        if case .ready(let transcript) = news { news = .ready(transcript.replacing(person.id, with: new)) }
        await cache.replace(person.id, with: new, from: serverID)
        await summaries?.peopleChanged(without: person.name, but: new?.name)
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
