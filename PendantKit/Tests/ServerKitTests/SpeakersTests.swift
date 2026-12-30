import Foundation
import PendantKit
import Testing
@testable import ServerKit
import TestSupport

// The intent is the brief of speakers on the iPhone: read who speaks, "copes with older caches and servers
// without them", and name, rename, remove and mark people. Every answer is an example from docs/api.

/// The recording in the transcript examples.
private let key = RecordingKey(pendantId: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123, firstPage: 100)
private let recordingID = "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a5"
private let anna = Person(id: "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677", name: "Anna")

/// The conversation example with something else in its transcript.
private func conversation(_ change: (inout [String: Any]) -> Void) throws -> Data {
    var answer = try #require(JSONSerialization.jsonObject(with: example("transcript-speakers")) as? [String: Any])
    var transcript = try #require(answer["transcript"] as? [String: Any])
    change(&transcript)
    answer["transcript"] = transcript
    return try JSONSerialization.data(withJSONObject: answer)
}

private func withoutSpeakers(_ transcript: inout [String: Any]) {
    transcript["speakers"] = nil
    transcript["speakers_status"] = nil
    transcript["segments"] = (transcript["segments"] as? [[String: Any]])?.map { $0.filter { $0.key != "speaker" } }
}

struct TurnTests {
    private func turns(_ answer: Data) throws -> [String?] {
        let transcript = try JSONDecoder.server.decode(TranscriptAnswer.self, from: answer).transcript
        return transcript.segments.indices.map { line in
            switch transcript.turn(startingAt: line) {
            case nil: nil
            case .unknown: "unknown"
            case .speaker(let speaker): speaker.person?.name ?? "\(speaker.number)"
            }
        }
    }

    @Test func aNameStandsAboveTheFirstLineOfEachTurn() throws {
        #expect(try turns(example("transcript-speakers")) == ["1", "Anna", "1", "Anna", "1", "Anna"])
        #expect(try turns(example("transcript")) == ["1", nil, nil])
    }

    /// The brief: "a line with no speaker does not look like the previous speaker's".
    @Test func aLineOfNobodyKnownIsATurnOfItsOwn() throws {
        let answer = try conversation { transcript in
            var segments = transcript["segments"] as! [[String: Any]]
            for line in [1, 2] { segments[line]["speaker"] = NSNull() }
            transcript["segments"] = segments
        }
        #expect(try turns(answer) == ["1", "unknown", nil, "Anna", "1", "Anna"])
    }

    /// docs/api, `lines_named`: "When they took every name off, `speakers` is empty and this is still true." Then
    /// somebody can still say who it was.
    @Test func everyLineIsOfNobodyKnownOnceItsNameWasTakenOff() throws {
        let answer = try conversation {
            withoutSpeakers(&$0)
            $0["speakers_status"] = "ready"
            $0["speakers"] = [Any]()
            $0["lines_named"] = true
        }
        #expect(try turns(answer) == ["unknown", nil, nil, nil, nil, nil])
    }

    @Test func nothingIsMissingWhereNoSpeakerIsKnown() throws {
        let older = try conversation(withoutSpeakers)
        #expect(try turns(older) == Array(repeating: nil, count: 6))
        let queued = try conversation {
            withoutSpeakers(&$0)
            $0["speakers_status"] = "queued"
            $0["speakers"] = [Any]()
        }
        #expect(try turns(queued) == Array(repeating: nil, count: 6))
    }

    /// docs/api, `PersonName`: "On one line. Spaces around it are dropped", and at most 100 characters.
    @Test(arguments: [("  Anna\n Maria ", "Anna Maria"), (" \n", nil), (String(repeating: "e\u{301}", count: 60), String(repeating: "e\u{301}", count: 50))])
    func sendsANameAsTheServerTakesIt(typed: String, name: String?) {
        #expect(Person.name(from: typed) == name)
    }
}

@MainActor
final class SpeakersTests {
    private let server = StandInServer()
    private let folder = Scratch.run.folder()

    deinit { try? FileManager.default.removeItem(at: folder) }

    private var cache: TranscriptCache { TranscriptCache(folder: folder) }

    private func transcript(
        of key: RecordingKey = key, on connection: ServerConnection, hidden: @escaping @MainActor () -> DeletedPages = { DeletedPages() }
    ) -> RecordingTranscript {
        RecordingTranscript(
            of: key, lastPage: 100, connection: connection, cache: cache, hidden: hidden,
            retryDelay: .milliseconds(10), laterDelay: .milliseconds(10)
        )
    }

    private func names(_ transcript: Transcript?) -> [String?]? { transcript?.speakers?.map { $0.person?.name } }

    private func names(_ transcript: RecordingTranscript) -> [String?]? {
        if case .ready(let words) = transcript.state { names(words) } else { nil }
    }

    /// The server works out who spoke minutes after the words, and cuts lines where the speaker changes.
    @Test func picksUpTheSpeakersThatFollowTheWords() async throws {
        let connection = try await pairedConnection(to: server)
        server.answer("GET /v1/transcript", .json(200, try conversation {
            withoutSpeakers(&$0)
            $0["speakers_status"] = "queued"
            $0["speakers"] = [Any]()
            $0["segments"] = Array(($0["segments"] as! [Any]).prefix(1))
        }))
        let transcript = transcript(on: connection)
        let following = Task { await transcript.follow() }
        try await wait { names(transcript) == [] }
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        await following.value
        #expect(names(transcript) == [nil, "Anna"])
        guard case .ready(let words) = transcript.state else { throw ServerError.notFound }
        #expect(words.segments.count == 6)
    }

    @Test(.needsUnlockedScreen) func aNameShowsAtOnceAndIsKept() async throws {
        let connection = try await pairedConnection(to: server)
        server.answer("GET /v1/transcript", .json(200, try conversation {
            $0["speakers"] = [["number": 1, "person": NSNull()], ["number": 2, "person": NSNull()]]
        }))
        let transcript = transcript(on: connection)
        await transcript.follow()
        try server.answer("PUT /v1/recordings/\(recordingID)/speakers/2", example: "transcript-speakers")
        try await transcript.name(.init(number: 2, person: nil), "Anna")
        #expect(try server.requests.last?.json == JSONSerialization.jsonObject(with: example("name-request")) as? NSDictionary)
        #expect(names(transcript) == [nil, "Anna"])
        #expect(await names(cache.entry(for: key, from: try #require(connection.serverID))?.transcript) == [nil, "Anna"])
    }

    private let naming = "PUT /v1/recordings/\(recordingID)/lines/speaker"

    /// Anna, and the lines the examples say she didn't speak.
    private func wrongLines(in transcript: RecordingTranscript) throws -> (speaker: Transcript.Speaker?, lines: [SeenLine]) {
        guard case .ready(let words) = transcript.state else { throw ServerError.notFound }
        return (words.speakers?.last, words.lines(ofTurnAt: 1) + words.lines(ofTurnAt: 3))
    }

    /// The task: "The owner can take a speaker's name off, or correct it on, only the lines someone else said".
    @Test(.needsUnlockedScreen) func aNameIsTakenOffSomeLinesOnly() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        let wrong = try wrongLines(in: transcript)
        server.answer(naming, .json(200, try conversation {
            var segments = $0["segments"] as! [[String: Any]]
            for line in [1, 3] { segments[line]["speaker"] = NSNull() }
            $0["segments"] = segments
            $0["lines_named"] = true
        }))
        try await transcript.name(wrong.lines, of: wrong.speaker, nil)
        #expect(try server.requests.last?.json == JSONSerialization.jsonObject(with: example("line-speaker-off-request")) as? NSDictionary)
        func speakers(_ transcript: Transcript?) -> [Int?]? { transcript?.segments.map(\.speaker) }
        guard case .ready(let words) = transcript.state else { throw ServerError.notFound }
        #expect(speakers(words) == [1, nil, 1, nil, 1, 2])
        #expect(await speakers(cache.entry(for: key, from: try #require(connection.serverID))?.transcript) == [1, nil, 1, nil, 1, 2])
        // The page follows again after this, and so gets the summary that is written again.
        #expect(transcript.timesCorrected == 1)
    }

    /// docs/api: "409 `transcript_changed`", when the recording was labeled again meanwhile.
    @Test func linesThatChangedMeanwhileAreSeenBeforeTheNextTry() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        let wrong = try wrongLines(in: transcript)
        try server.answer(naming, 409, example: "error-transcript-changed")
        server.answer("GET /v1/transcript", .json(200, try conversation {
            $0["speakers"] = [["number": 1, "person": NSNull()], ["number": 2, "person": NSNull()]]
        }))
        await #expect { try await transcript.name(wrong.lines, of: wrong.speaker, "Ben") } throws: { ($0 as? ServerError)?.saysItChanged == true }
        #expect(names(transcript) == [nil, nil])
    }

    /// An app can be newer than its server. "Look again" would send somebody in circles there.
    @Test func aServerWithoutSingleLinesIsSaidToBeTooOld() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        let wrong = try wrongLines(in: transcript)
        try server.answer(naming, 404, example: "error-not-found")
        try server.answer("GET /v1/recordings/\(recordingID)/transcript", example: "transcript-speakers")
        await #expect(throws: ServerError.cannotNameLines) { try await transcript.name(wrong.lines, of: wrong.speaker, nil) }
        try server.answer("GET /v1/recordings/\(recordingID)/transcript", 404, example: "error-not-found")
        await #expect(throws: ServerError.notFound) { try await transcript.name(wrong.lines, of: wrong.speaker, nil) }
    }

    /// The server numbers the speakers anew for what is left. The transcript in the example ends at page 118.
    @Test(.needsUnlockedScreen) func aNumberFromBeforeTheEndWasDeletedNamesNobody() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        try server.answer("PUT /v1/recordings/\(recordingID)/speakers/2", example: "transcript-speakers")
        var hidden = DeletedPages()
        let first = transcript(on: connection) { hidden }
        await first.follow()
        #expect(first.saidThrough == 118)
        let source = PageStore.Source(deviceID: key.pendantId, storageInstance: key.storageInstance)
        // Another recording, and one that comes after.
        hidden = DeletedPages([Deletion(source: source, pages: 119...140, askedAt: .now)])
        #expect(first.saidThrough == 118)
        hidden = DeletedPages([Deletion(source: source, pages: 118...118, askedAt: .now)])
        #expect(first.saidThrough == nil)
        await #expect(throws: ServerError.notFound) { try await first.name(.init(number: 2, person: nil), "Anna") }

        // This one has the words from the cache only, and has not heard of the deletion.
        hidden = DeletedPages()
        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        let second = transcript(on: connection) { hidden }
        let following = Task { await second.follow() }
        try await wait { second.saidThrough == 118 }
        following.cancel()
        await following.value
        let shorter = String(decoding: try example("transcript-speakers"), as: UTF8.self).replacing("\"last_page\": 118", with: "\"last_page\": 117")
        server.answer("GET /v1/transcript", .json(200, Data(shorter.utf8)))
        await #expect(throws: ServerError.notFound) { try await second.name(.init(number: 2, person: nil), "Anna") }
        #expect(second.saidThrough == 117)
        #expect(!server.requests.contains { $0.line.hasPrefix("PUT") })
        // Asked anew, about the words that are left, it goes through.
        try await second.name(.init(number: 2, person: nil), "Anna")
        #expect(server.requests.last?.line.hasPrefix("PUT") == true)
    }

    /// Someone can name a speaker while the app asks for the transcript once more.
    @Test(.needsUnlockedScreen) func anAnswerFromBeforeANameDoesNotUndoIt() async throws {
        let connection = try await pairedConnection(to: server)
        let unnamed = try conversation { $0["speakers"] = [["number": 1, "person": NSNull()], ["number": 2, "person": NSNull()]] }
        let first = transcript(on: connection)
        server.answer("GET /v1/transcript", .json(200, unnamed))
        await first.follow()

        let arrives = DispatchSemaphore(value: 0)
        server.answer("GET /v1/transcript", .held(arrives, 200, unnamed))
        let transcript = transcript(on: connection)
        let asked = server.requests.count
        let following = Task { await transcript.follow() }
        try await wait { server.requests.count > asked }
        try server.answer("PUT /v1/recordings/\(recordingID)/speakers/2", example: "transcript-speakers")
        // The words came from the cache, so the server's own name for the recording has to be asked for.
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        try await transcript.name(.init(number: 2, person: nil), "Anna")
        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        let answered = server.requests.count
        arrives.signal()
        // Once it asks again, it has dealt with the older answer.
        try await wait { server.requests.count > answered }
        #expect(names(transcript) == [nil, "Anna"])
        following.cancel()
        await following.value
    }

    /// The same while the server takes a request to transcribe again, whose answer has the transcript too.
    @Test(.needsUnlockedScreen) func anAnswerToTranscribingAgainFromBeforeANameDoesNotUndoIt() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()

        let again = "POST /v1/recordings/\(recordingID)/transcript", arrives = DispatchSemaphore(value: 0)
        server.answer(again, .held(arrives, 202, try conversation { $0["again"] = "queued" }))
        let asking = Task { try await transcript.askAgain() }
        try await wait { server.requests.last?.line == again }
        let renamed = String(decoding: try example("person"), as: UTF8.self).replacing("Anna", with: "Anna Maria")
        server.answer("PATCH /v1/people/\(anna.id)", .json(200, Data(renamed.utf8)))
        try await transcript.rename(anna, "Anna Maria")
        arrives.signal()
        try await asking.value
        #expect(names(transcript) == [nil, "Anna Maria"])
        #expect(await names(cache.entry(for: key, from: try #require(connection.serverID))?.transcript) == [nil, "Anna Maria"])
        // The page follows again after this, and so learns that a new transcript is on its way.
        #expect(transcript.timesAskedAgain == 1)
    }

    /// The brief: "changing the name everywhere" and "removing the person". Other recordings are read from
    /// this iPhone first, and must not bring the old name back.
    @Test(.needsUnlockedScreen) func aChangedNameChangesInEveryRecordingOnThisIPhone() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        let other = RecordingKey(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: 500)
        await self.transcript(of: other, on: connection).follow()
        let id = try #require(connection.serverID)
        #expect(await names(cache.entry(for: other, from: id)?.transcript) == [nil, "Anna"])

        let renamed = String(decoding: try example("person"), as: UTF8.self).replacing("Anna", with: "Anna Maria")
        server.answer("PATCH /v1/people/\(anna.id)", .json(200, Data(renamed.utf8)))
        try await transcript.rename(anna, "Anna Maria")
        #expect(server.requests.last?.json == ["name": "Anna Maria"])
        #expect(names(transcript) == [nil, "Anna Maria"])
        #expect(await names(cache.entry(for: other, from: id)?.transcript) == [nil, "Anna Maria"])

        server.answer("DELETE /v1/people/\(anna.id)", .json(204, Data()))
        try await transcript.remove(anna)
        #expect(names(transcript) == [nil, nil])
        #expect(await names(cache.entry(for: other, from: id)?.transcript) == [nil, nil])
        #expect(await cache.entry(for: other, from: id)?.transcript.segments.count == 6)
    }

    @Test func aNameSomebodyElseHasIsRefusedAndChangesNothing() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        try server.answer("PATCH /v1/people/\(anna.id)", 409, example: "error-name-taken")
        await #expect(throws: ServerError.refused(status: 409, code: "name_taken", message: "Someone else already has that name.")) {
            try await transcript.rename(anna, "Ben")
        }
        #expect(names(transcript) == [nil, "Anna"])
    }

    /// Somebody can be removed on another device while their name is still on this screen.
    @Test func looksAgainWhenThePersonIsGone() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = transcript(on: connection)
        await transcript.follow()
        server.answer("GET /v1/transcript", .json(200, try conversation {
            $0["speakers"] = [["number": 1, "person": NSNull()], ["number": 2, "person": NSNull()]]
        }))
        try server.answer("PATCH /v1/people/\(anna.id)", 404, example: "error-not-found")
        await #expect(throws: ServerError.notFound) { try await transcript.rename(anna, "Anna Maria") }
        #expect(names(transcript) == [nil, nil])
    }

    /// The brief: "mark one named person as themselves and take that back".
    @Test func marksOnePersonAsYourselfAndTakesItBack() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/people", example: "people")
        let people = NamedPeople(connection: connection)
        await people.refresh()
        #expect(people.all?.map(\.name) == ["Anna", "Ben"])
        #expect(people.selfID == anna.id)

        server.answer("PUT /v1/people/self", .json(204, Data()))
        try await people.markSelf(nil)
        #expect(try server.requests.last?.json == JSONSerialization.jsonObject(with: example("self-clear")) as? NSDictionary)
        #expect(people.selfID == nil)
        try await people.markSelf(anna)
        #expect(try server.requests.last?.json == JSONSerialization.jsonObject(with: example("self-request")) as? NSDictionary)
        #expect(people.selfID == anna.id)

        server.answer("PUT /v1/people/self", .failure(.cannotConnectToHost))
        await #expect(throws: ServerError.notReachable) { try await people.markSelf(nil) }
        #expect(people.selfID == anna.id)
    }

    /// The web app had this bug: a list asked for before the mark, and answered after it, undid it.
    @Test func anOlderListDoesNotUndoAMark() async throws {
        let connection = try await pairedConnection(to: server)
        let arrives = DispatchSemaphore(value: 0)
        server.answer("GET /v1/people", .held(arrives, 200, try example("people")))
        let people = NamedPeople(connection: connection)
        let refreshing = Task { await people.refresh() }
        try await wait { server.requests.last?.line == "GET /v1/people" }
        server.answer("PUT /v1/people/self", .json(204, Data()))
        try await people.markSelf(nil)
        arrives.signal()
        await refreshing.value
        #expect(people.selfID == nil)
    }
}
