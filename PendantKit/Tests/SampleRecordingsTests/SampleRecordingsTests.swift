import Foundation
import PendantKit
import PendantSimulator
import Testing
@testable import SampleRecordings
@testable import ServerKit

// The intent is the project's plan for samples: somebody without a pendant and without a server can
// try every feature, and the samples live in a store of their own that is deleted on leaving, never
// go to a server and need no network.

/// 10:30 on a Saturday in Chicago.
private let now = Date(timeIntervalSince1970: 1_798_302_600)
private let calendar = {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "America/Chicago")!
    return calendar
}()

@MainActor
final class SampleRecordingsTests {
    private let parent = URL.temporaryDirectory.appending(path: UUID().uuidString)

    deinit { try? FileManager.default.removeItem(at: parent) }

    private func open(at time: Date = now) async throws -> SampleRecordings {
        try await SampleRecordings(in: parent, now: time, calendar: calendar)
    }

    /// Connects and syncs the way the app does, until every sample recording is saved.
    private func sync(_ samples: SampleRecordings) async throws -> [Recording] {
        let session = PendantSession(transport: samples.pendant, store: samples.store, history: samples.history)
        let running = Task { await session.run() }
        await session.connect()
        for await snapshot in session.snapshots {
            if case .finished = snapshot.sync { break }
            if case .failed(let reason) = snapshot.sync { Issue.record("The sync failed: \(reason)"); break }
        }
        await session.disconnect()
        running.cancel()
        return try await samples.store.recordings()
    }

    private func transcript(of recording: Recording, in samples: SampleRecordings) async throws -> TranscriptAnswer {
        try await samples.server.perform {
            try await $0.transcript(
                pendantId: recording.source.deviceID, storageInstance: recording.source.storageInstance,
                firstPage: recording.pages.lowerBound
            )
        }
    }

    @Test func everySyncedRecordingHasATranscriptThatFitsItsAudio() async throws {
        let samples = try await open()
        let recordings = try await sync(samples)
        #expect(recordings.map(\.duration) == [11.74, 18.92, 26.5, 8])
        #expect(recordings.map(\.startedAt) == [
            "2026-12-26T16:10:00Z", "2026-12-25T20:40:00Z", "2026-12-25T14:12:00Z", "2026-12-25T13:50:00Z",
        ].map { try? Date($0, strategy: .iso8601) })

        for recording in recordings {
            let answer = try await transcript(of: recording, in: samples)
            #expect(answer.recording.lastPage == recording.pages.upperBound)
            #expect(answer.recording.startedAt == recording.startedAt)
            #expect(Double(answer.recording.durationMs) / 1000 == recording.duration)
            #expect(answer.transcript.status == .ready)
            // Tapping a word plays from its time, so each one has to be findable in its line, and in order.
            let words = answer.transcript.segments.flatMap(\.words)
            #expect(answer.transcript.segments.allSatisfy { line in line.wordRanges.allSatisfy { $0 != nil } })
            #expect(words.allSatisfy { $0.startMs < $0.endMs })
            #expect(zip(words, words.dropFirst()).allSatisfy { $0.endMs <= $1.startMs })
            // Nobody speaks in the first of them, so that the list has one to hide.
            #expect(answer.recording.hasWords == (recording != recordings.last))
            #expect(words.last.map { Double($0.endMs) / 1000 <= recording.duration } == answer.recording.hasWords.flatMap { $0 ? true : nil })
        }
    }

    @Test(arguments: [
        ("plumber", ["Kitchen sink and garden tap"], ["plumber"]),
        ("dent", ["Three reminders"], ["dentist,"]),
        ("CAR lunch", ["Engine light, and a time at the garage"], ["car", "lunch."]),
        ("When is the mechanic free?", ["Engine light, and a time at the garage"], [
            "Okay, no problem. Bring it in tomorrow at nine and we will take a look at it for you.",
        ]),
        ("submarine", [], []),
    ])
    func searchFindsWhatWasSaid(query: String, titles: [String], words: [String]) async throws {
        let answers = try SampleServer.samples()
        let found = try answers.get("/v1/search", ["q": query])["results"] as? [[String: Any]] ?? []
        #expect(found.map { ($0["recording"] as? [String: Any])?["title"] as? String } == titles)
        #expect(found.flatMap { ($0["matches"] as? [[String: Any]] ?? []).map { $0["text"] as? String } } == words)
    }

    /// The intent is the owner's ask that a word nobody said doesn't hide where the others were said, and is named.
    @Test func searchNamesTheOneWordThatWasNotSaid() async throws {
        let answers = try SampleServer.samples()
        let answer = try answers.get("/v1/search", ["q": "bread Emma"])
        #expect((answer["results"] as? [Any])?.isEmpty == true)
        let found = try #require(answer["partial_results"] as? [[String: Any]])
        #expect(found.map { ($0["recording"] as? [String: Any])?["title"] as? String } == ["Kitchen sink and garden tap"])
        #expect(found.map { $0["missing_word"] as? String } == ["Emma"])
        #expect(try fields(answer) == fields(example("search-partial")))
        // Two that nobody said are too many.
        #expect((try answers.get("/v1/search", ["q": "bread Emma Brandon"])["partial_results"] as? [Any])?.isEmpty == true)
    }

    @Test(arguments: [
        ("What did the garage say about the car?", ["The garage will look at the car tomorrow at nine.", "If they have the part, you can pick the car up after lunch."]),
        ("When can I pick up the car?", ["If they have the part, you can pick the car up after lunch."]),
        ("What do I need to buy?", ["You wanted to buy coffee, call the dentist and send the project notes on Friday."]),
        ("Who won the match?", []),
    ])
    func aQuestionIsAnsweredFromWhatWasSaid(question: String, sentences: [String]) async throws {
        let answers = try SampleServer.samples()
        let claims = try answers.post("/v1/ask", ["question": question])["claims"] as? [[String: Any]] ?? []
        #expect(claims.map { $0["text"] as? String } == sentences)
    }

    /// The examples are checked against the API's description by the server's tests, so an answer
    /// with their fields is one the app can read, also the parts it does not show yet.
    @Test func everyAnswerHasTheFieldsOfTheAPI() throws {
        let answers = try SampleServer.samples()
        let transcript = ["pendant_id": "81", "storage_instance": "2026", "first_page": "121"]
        // The example of who is asked has a company and a tool too, and the samples have neither.
        #expect(try fields(answers.get("/v1/me")).isSubset(of: fields(example("me"))))
        #expect(try fields(answers.post("/v1/pair", ["code": "samples"])) == fields(example("pair-response")))
        #expect(try fields(answers.get("/v1/recordings")).isSubset(of: fields(example("recordings"))))
        #expect(try fields(answers.get("/v1/transcript", transcript)) == fields(example("transcript")))
        #expect(try fields(answers.get("/v1/search", ["q": "dentist"])) == fields(example("search")))
        #expect(try fields(answers.post("/v1/ask", ["question": "Who is my dentist?"])) == fields(example("ask")))
        #expect(try fields(answers.get("/v1/recaps")) == fields(example("recaps")))
    }

    /// At 0:10 the newest sample, from 20 minutes ago, is on the day the recap is about.
    @Test(.timeLimit(.minutes(1)), arguments: [now, now.addingTimeInterval(-(10 * 60 + 20) * 60)])
    func everyConversationHasATitleAndTheFirstDayARecap(openedAt time: Date) async throws {
        let samples = try await open(at: time)
        let keys = try await sync(samples).map {
            RecordingKey(pendantId: $0.source.deviceID, storageInstance: $0.source.storageInstance, firstPage: $0.pages.lowerBound)
        }
        let summaries = RecordingSummaries(cache: samples.transcripts)
        let following = Task { await summaries.follow(samples.server) }
        defer { following.cancel() }
        while summaries.title(of: keys[0]) == nil { try await Task.sleep(for: .milliseconds(10)) }
        #expect(keys.map { summaries.title(of: $0) } == ["Three reminders", "Engine light, and a time at the garage", "Kitchen sink and garden tap", nil])

        // It stands with the garage, the newer of the two it is about.
        let recaps = summaries.recaps(for: keys)
        #expect(Array(recaps.keys) == [keys[1]])
        let recap = try #require(recaps[keys[1]]?.first)
        #expect(recap.text?.hasPrefix("You had breakfast after the drive back from the lake") == true)
        #expect(recap.newestFirst.map { $0.item.text } == [
            "Bring the car in tomorrow at nine", "Ask about the garden tap too", "Call the plumber about the kitchen sink",
        ])
    }

    @Test func aSpeakerCanBeNamedCorrectedAndForgotten() async throws {
        let samples = try await open()
        let recordings = try await sync(samples)
        let (garage, kitchen) = (try await transcript(of: recordings[1], in: samples), try await transcript(of: recordings[2], in: samples))
        func names(_ answer: TranscriptAnswer) -> [String?] { answer.transcript.speakers?.map { $0.person?.name } ?? [] }
        /// Who the list of recordings names, in the garage and in the kitchen.
        func listed() async throws -> [[String]?] {
            let all = try await samples.server.perform { try await $0.recordings() }.recordings
            return [garage, kitchen].map { shown in all.first { $0.id == shown.recording.id }?.people }
        }
        #expect((names(garage), names(kitchen)) == ([nil, nil], [nil, nil]))
        #expect(try await listed() == [[], []])

        let named = try await samples.server.perform { try await $0.nameSpeaker(2, in: garage.recording.id, "Emma") }
        #expect(names(named) == [nil, "Emma"])
        // Choosing somebody who has a name already is naming them again, whatever the capitals.
        let both = try await samples.server.perform { try await $0.nameSpeaker(1, in: kitchen.recording.id, "emma") }
        #expect(names(both) == ["Emma", nil])
        _ = try await samples.server.perform { try await $0.nameSpeaker(2, in: kitchen.recording.id, "Adam") }
        let people = try await samples.server.perform { try await $0.people() }
        #expect(people.people.map(\.name) == ["Adam", "Emma"])
        #expect(people.selfId == nil)
        let (adam, emma) = (people.people[0].id, people.people[1].id)
        // Adam says more in the kitchen than Emma.
        #expect(try await listed() == [["Emma"], ["Adam", "Emma"]])

        try await samples.server.perform { try await $0.markSelf(emma) }
        #expect(try await samples.server.perform { try await $0.people() }.selfId == emma)
        // A row names who else was there.
        #expect(try await listed() == [[], ["Adam"]])
        await #expect(throws: ServerError.refused(status: 409, code: "name_taken", message: "Someone else already has that name.")) {
            try await samples.server.perform { try await $0.renamePerson(adam, "Emma") }
        }
        #expect(try await samples.server.perform { try await $0.renamePerson(adam, "Ben") }.name == "Ben")
        #expect(names(try await transcript(of: recordings[2], in: samples)) == ["Emma", "Ben"])

        try await samples.server.perform { try await $0.removePerson(emma) }
        #expect(names(try await transcript(of: recordings[1], in: samples)) == [nil, nil])
        #expect(names(try await transcript(of: recordings[2], in: samples)) == [nil, "Ben"])
        let left = try await samples.server.perform { try await $0.people() }
        #expect(left.people.map(\.name) == ["Ben"])
        #expect(left.selfId == nil)
        await #expect(throws: ServerError.notFound) { try await samples.server.perform { try await $0.nameSpeaker(3, in: garage.recording.id, "Carl") } }
    }

    /// The task: "The owner can take a speaker's name off, or correct it on, only the lines someone else said".
    @Test func singleLinesCanLoseTheirNameOrGetAnother() async throws {
        let samples = try await open()
        let recordings = try await sync(samples)
        let kitchen = try await transcript(of: recordings[2], in: samples)
        let id = kitchen.recording.id
        /// Who says each line, from the first.
        func said(_ answer: TranscriptAnswer) -> [String?] {
            answer.transcript.segments.map { line in
                answer.transcript.speakers?.first { $0.number == line.speaker }.map { $0.person?.name ?? "\($0.number)" }
            }
        }
        func name(_ line: Int, _ name: String?) async throws -> TranscriptAnswer {
            let lines = kitchen.transcript.lines(ofTurnAt: line)
            return try await samples.server.perform { try await $0.nameLines(lines, in: id, name) }
        }
        #expect(said(kitchen) == ["1", "2", "1", "2", "1", "2"])
        _ = try await samples.server.perform { try await $0.nameSpeaker(2, in: id, "Emma") }
        #expect(try await said(name(1, nil)) == ["1", nil, "1", "Emma", "1", "Emma"])
        #expect(try await said(name(1, "Adam")) == ["1", "Adam", "1", "Emma", "1", "Emma"])
        #expect(try await said(name(4, "emma")) == ["1", "Adam", "1", "Emma", "Emma", "Emma"])
        #expect(try await samples.server.perform { try await $0.recordings() }.recordings.first { $0.id == id }?.people == ["Emma", "Adam"])

        // Nobody is left in lines that were given to somebody who is removed.
        let adam = try #require(try await samples.server.perform { try await $0.people() }.people.first)
        try await samples.server.perform { try await $0.removePerson(adam.id) }
        #expect(try await said(transcript(of: recordings[2], in: samples)) == ["1", nil, "1", "Emma", "Emma", "Emma"])
        for line in kitchen.transcript.segments.indices { _ = try await name(line, nil) }
        let nobody = try await transcript(of: recordings[2], in: samples).transcript
        #expect((nobody.speakers, nobody.namesTurns) == ([], true))
    }

    @Test func aLineAndATitleCanBeCorrectedAndTakenBack() async throws {
        let samples = try await open()
        let garage = try await transcript(of: sync(samples)[1], in: samples)
        let (id, heard) = (garage.recording.id, garage.transcript.segments)
        func correct(_ line: Int, _ was: String, _ text: String) async throws -> CorrectionAnswer {
            let asked = CorrectedLine(startMs: heard[line].startMs, number: 1, count: 1, was: was, text: text)
            return try await samples.server.perform { try await $0.correct([asked], in: id) }
        }
        #expect(heard[1].text == "Okay, no problem. Bring it in tomorrow at nine and we will take a look at it for you.")

        let corrected = try await correct(1, heard[1].text, "Okay, no problem. Bring it in tomorrow at half past ten and we will take a look at it for you.")
        let line = corrected.opened.transcript.segments[1]
        #expect(line.text == "Okay, no problem. Bring it in tomorrow at half past ten and we will take a look at it for you.")
        #expect(line.heard == heard[1].text)
        // The words around "nine" play from where they are said, and those in its place share its time.
        #expect(line.words.map(\.text) == line.text.split(separator: " ").map(String.init))
        #expect(line.words.prefix(8) + line.words.suffix(10) == heard[1].words.prefix(8) + heard[1].words.suffix(10))
        #expect(line.words[8].startMs == heard[1].words[7].endMs)
        #expect(line.words[10].endMs == heard[1].words[9].startMs)
        #expect(zip(line.words, line.words.dropFirst()).allSatisfy { $0.endMs <= $1.startMs })
        // Three words for one say nothing about another line.
        #expect(corrected.sameWords?.lines == [])

        // One word for another is offered where it is said too, with the signs around it.
        let van = try await correct(0, heard[0].text, heard[0].text.replacing("car.", with: "van."))
        #expect(van.sameWords?.words.map { [$0.heard, $0.corrected] } == [["car", "van"]])
        let offered = try #require(van.sameWords?.lines)
        #expect(offered.map(\.text) == ["It depends on the part, honestly. If we have it here, you can pick the van up after lunch."])
        _ = try await samples.server.perform { try await $0.correct(offered, in: id) }
        #expect(try await samples.server.perform { try await $0.search("van") }.results.flatMap { $0.matches.map(\.text) } == ["van."])
        #expect(try await samples.server.perform { try await $0.ask("When can I pick up the car?") }.claims.flatMap { $0.citations.map(\.match.text) } == offered.map(\.text))

        // What it was read as has to be what is there.
        await #expect(throws: ServerError.notFound) { try await correct(0, heard[0].text, "Hello.") }
        let back = try await correct(1, line.text, heard[1].text).opened.transcript.segments[1]
        #expect(back == heard[1])

        let entitled = try await samples.server.perform { try await $0.entitle(id, "The van", was: nil) }.opened
        #expect((entitled.recording.title, entitled.summary?.title) == ("The van", "The van"))
        #expect(entitled.corrections?.writtenTitle == "Engine light, and a time at the garage")
        #expect(try await samples.server.perform { try await $0.recaps() }.recaps.flatMap { $0.recordings.map(\.title) }.contains("The van"))
        let written = try await samples.server.perform { try await $0.entitle(id, nil, was: "The van") }.opened
        #expect((written.recording.title, written.corrections?.writtenTitle) == ("Engine light, and a time at the garage", nil))
    }

    @Test func noPageCanBeUploaded() async throws {
        let samples = try await open()
        let page = PageKey(pendantId: 81, storageInstance: 2026, pageIndex: 100, sha256: String(repeating: "0", count: 64))
        await #expect(throws: ServerError.notFound) { try await samples.server.perform { try await $0.checkPages([page]) } }
        await #expect(throws: ServerError.notFound) {
            try await samples.server.perform { try await $0.uploadPages([PageUpload(key: page, body: Data([1]), session: 1, run: 1)]) }
        }
    }

    @Test func aRequestToAnyOtherAddressFailsWithoutTheNetwork() async throws {
        let answers = try SampleServer.samples()
        // Loopback would refuse the connection, and an unknown name would not be found by a name server.
        // Only this answers at once that there is no such host for an address made of numbers.
        await #expect { try await answers.session.data(from: URL(string: "http://127.0.0.1:9/v1/me")!) } throws: {
            ($0 as? URLError)?.code == .cannotFindHost
        }
    }

    @Test func aSampleIsSharedWithItsWordsAndDeletedOnLeaving() async throws {
        let samples = try await open()
        let recording = try #require(try await sync(samples).first)
        let sharing = RecordingSharing(
            connection: samples.server, cache: samples.transcripts, hidden: { DeletedPages() },
            copies: TemporaryCopies(folder: samples.folder), timeZone: calendar.timeZone
        )
        let files = try await sharing.files(for: [recording]) { try await samples.store.opusPackets(in: $0) }
        #expect(files.urls.map(\.lastPathComponent) == ["2026-12-26_10-10-00.m4a", "2026-12-26_10-10-00.txt"])
        #expect((files.encrypted, files.withoutWords) == (0, 0))
        #expect(try String(contentsOf: #require(files.urls.last), encoding: .utf8).contains("call the dentist"))

        samples.close()
        #expect(try FileManager.default.contentsOfDirectory(atPath: parent.path).isEmpty)
    }

    @Test func aSampleIsDeletedAndNoServerIsWaitedFor() async throws {
        let samples = try await open()
        let recordings = try await sync(samples)
        let deletions = Deletions(
            store: samples.store, server: samples.server, backup: nil, cache: samples.transcripts,
            copies: TemporaryCopies(folder: samples.folder)
        )
        try await deletions.delete([recordings[0], recordings[1]])
        #expect(try await samples.store.recordings() == [recordings[2], recordings[3]])
        #expect(deletions.hidden.overlap(recordings[0].pages, from: recordings[0].source))
        #expect(!deletions.isWaitingForServer)

        let newest = try #require(deletions.recentlyDeleted.first { $0.startedAt == recordings[0].startedAt })
        try await deletions.putBack(newest)
        let older = try #require(deletions.recentlyDeleted.first)
        try await deletions.deleteNow(older)
        #expect(deletions.recentlyDeleted.isEmpty)
        // The simulated pendant has cleared every conversation, so nothing is left to wait for.
        #expect((deletions.waitingForPendant, deletions.notErasedYet) == (0, 0))
        #expect(!deletions.isWaitingForServer)
        #expect(try await samples.store.recordings() == [recordings[0], recordings[2], recordings[3]])
        #expect(try await samples.store.deletions().filter { $0.erasedAt != nil }.map(\.pages) == [recordings[1].pages])
    }

    @Test(.needsUnlockedScreen) func leavingDeletesEverything() async throws {
        let samples = try await open()
        let recording = try #require(try await sync(samples).first)
        let answer = try await transcript(of: recording, in: samples)
        let key = RecordingKey(
            pendantId: recording.source.deviceID, storageInstance: recording.source.storageInstance, firstPage: recording.pages.lowerBound
        )
        try await samples.transcripts.save(.init(serverID: "samples", lastPage: recording.pages.upperBound, transcript: answer.transcript), for: key)
        #expect(try FileManager.default.contentsOfDirectory(atPath: samples.folder.path).contains("pages.sqlite"))

        samples.close()
        #expect(try FileManager.default.contentsOfDirectory(atPath: parent.path).isEmpty)
        await #expect(throws: ServerError.notReachable) { try await samples.server.perform { try await $0.me() } }
    }

    @Test func openingDeletesWhatAnEndedAppLeftBehind() async throws {
        let left = try await open()
        let samples = try await open()
        #expect(left.folder != samples.folder)
        #expect(try FileManager.default.contentsOfDirectory(atPath: parent.path) == [samples.folder.lastPathComponent])
    }
}

private extension SampleServer {
    static func samples() throws -> SampleServer {
        let content = try SampleContent.bundled()
        return SampleServer(content, try SampleTimeline(content, now: now, calendar: calendar), calendar: calendar)
    }

    func get(_ path: String, _ query: [String: String] = [:]) throws -> [String: Any] {
        try read(answer(Request(method: "GET", path: path, query: query, body: Data())))
    }

    func post(_ path: String, _ body: [String: String]) throws -> [String: Any] {
        try read(answer(Request(method: "POST", path: path, query: [:], body: JSONEncoder().encode(body))))
    }

    private func read(_ answer: (Int, Data)) throws -> [String: Any] {
        #expect((200..<300).contains(answer.0))
        return try #require(try JSONSerialization.jsonObject(with: answer.1) as? [String: Any])
    }
}

private func example(_ name: String) throws -> Any {
    let repository = URL(filePath: #filePath).appending(path: "../../../..").standardized
    return try JSONSerialization.jsonObject(with: Data(contentsOf: repository.appending(path: "docs/api/examples/\(name).json")))
}

/// The path of every field, such as `recording.title`. A list stands for what is in it.
private func fields(_ json: Any, _ path: String = "") -> Set<String> {
    switch json {
    case let object as [String: Any]:
        object.reduce(into: []) { $0.formUnion(fields($1.value, path + "." + $1.key).union([path + "." + $1.key])) }
    case let list as [Any]:
        list.reduce(into: []) { $0.formUnion(fields($1, path)) }
    default: []
    }
}
