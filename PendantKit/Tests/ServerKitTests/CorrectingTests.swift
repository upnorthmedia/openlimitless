import Foundation
import PendantKit
import Testing
@testable import ServerKit
import TestSupport

// A correction is kept until its owner takes it back, and none is lost or written over unseen. The answers are the
// API's examples. What the server does with a correction is tested in server/tests/test_corrections.py.

@MainActor
final class CorrectingTests {
    private let server = StandInServer()
    private var connection: ServerConnection?
    private let folder = Scratch.run.folder()
    private static let recording = "/v1/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4"
    private let lines = "PUT \(recording)/lines", title = "PUT \(recording)/title"
    private let heard = "Hello from the stimulated pendant, this is a made up recording, used to test the app"
    private let right = "Hello from the simulated pendant, this is a made up recording, used to test the app"

    deinit { try? FileManager.default.removeItem(at: folder) }

    /// - Parameter change: what is different in the example.
    private func answer(_ name: String, _ change: (inout [String: Any]) -> Void = { _ in }) throws -> StandInServer.Answer {
        var answer = try #require(JSONSerialization.jsonObject(with: example(name)) as? [String: Any])
        change(&answer)
        return try .json(200, JSONSerialization.data(withJSONObject: answer))
    }

    /// The example as it was before somebody corrected its first line.
    private func misheard() throws -> StandInServer.Answer {
        try answer("transcript-corrected") { answer in
            var transcript = answer["transcript"] as! [String: Any]
            var segments = transcript["segments"] as! [[String: Any]]
            segments[0]["text"] = heard
            segments[0]["heard"] = NSNull()
            transcript["segments"] = segments
            answer["transcript"] = transcript
        }
    }

    private func opened(
        on connection: ServerConnection, hidden: @escaping @MainActor () -> DeletedPages = { DeletedPages() }
    ) -> RecordingTranscript {
        RecordingTranscript(
            of: RecordingKey(pendantId: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123, firstPage: 100), lastPage: 108,
            connection: connection, cache: TranscriptCache(folder: folder), hidden: hidden,
            retryDelay: .milliseconds(10), laterDelay: .milliseconds(10)
        )
    }

    private func words(of transcript: RecordingTranscript) throws -> Transcript {
        guard case .ready(let words) = transcript.state else { throw ServerError.notFound }
        return words
    }

    private func firstLine(_ transcript: RecordingTranscript) throws -> Transcript.Segment {
        try #require(words(of: transcript).segments.first)
    }

    private let first = Transcript.LineID(startMs: 0, number: 1, count: 1)

    /// Reads it once, with a summary that is as good as it gets.
    private func read(_ answer: StandInServer.Answer) async throws -> RecordingTranscript {
        let connection = try await pairedConnection(to: server)
        self.connection = connection
        server.answer("GET /v1/transcript", answer)
        let transcript = opened(on: connection)
        let following = Task { await transcript.follow() }
        try await wait { transcript.state != .loading }
        following.cancel()
        // The words are on the page before they are saved, and some tests read the saved ones next.
        await following.value
        return transcript
    }

    private func sent() throws -> [CorrectedLine] {
        let body = try #require(server.requests.last { $0.line == lines }).body
        return try JSONDecoder.server.decode([String: [CorrectedLine]].self, from: body)["lines"] ?? []
    }

    @Test(.needsUnlockedScreen) func correctsALineAndReadsItWhileTheServerIsAway() async throws {
        let transcript = try await read(misheard())
        let correcting = Correcting(transcript)
        let line = try firstLine(transcript)
        try server.answer(lines, example: "transcript-corrected")
        #expect(await correcting.correct(line, id: first, to: "  \(right)\n"))
        #expect(try sent() == [CorrectedLine(startMs: 0, number: 1, count: 1, was: heard, text: right)])
        #expect(try firstLine(transcript).text == right)
        #expect(try firstLine(transcript).heard == heard)

        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        server.answer(lines, .failure(.cannotConnectToHost))
        let later = try opened(on: #require(connection))
        async let _ = later.follow()
        try await wait { later.state != .loading }
        #expect(try firstLine(later).text == right)
        #expect(later.corrections?.unplaced.map(\.corrected) == ["budget"])

        // What isn't saved isn't shown as if it were.
        #expect(try await !correcting.undo(firstLine(transcript), id: first))
        #expect(correcting.problem(with: .line(first)) == .notReachable)
        #expect(correcting.problem(with: .title) == nil)
        #expect(try firstLine(transcript).text == right)
    }

    @Test func offersTheOtherLinesOnceAndGivesThemBack() async throws {
        let transcript = try await read(misheard())
        let correcting = Correcting(transcript)
        let other = CorrectedLine(
            startMs: 9800, number: 2, count: 2, was: "the project notes on Friday.", text: "the project nodes on Friday."
        )
        let offering = try answer("transcript-corrected") { answer in
            answer["same_words"] = [
                "words": [["heard": "notes", "corrected": "nodes"]],
                "lines": [
                    ["start_ms": other.startMs, "number": other.number, "count": other.count, "was": other.was, "text": other.text],
                ],
            ]
        }
        server.answer(lines, offering)
        #expect(try await correcting.correct(firstLine(transcript), id: first, to: right))
        #expect(correcting.offer?.line == first)
        #expect(correcting.offer?.same.lines == [other])

        try server.answer(lines, example: "transcript-corrected")
        #expect(await correcting.takeOffer())
        #expect(try sent() == [other])
        #expect(correcting.offer?.isTaken == true)
        #expect(await correcting.takeOffer())
        let back = CorrectedLine(startMs: other.startMs, number: 2, count: 2, was: other.text, text: other.was)
        #expect(try sent() == [back])
        #expect(correcting.offer?.isTaken == false)

        // Undoing the first line leaves nothing to offer: its words are the wrong ones again.
        server.answer(lines, offering)
        #expect(try await correcting.undo(firstLine(transcript), id: first))
        #expect(try sent() == [CorrectedLine(startMs: 0, number: 1, count: 1, was: right, text: heard)])
        #expect(correcting.offer == nil)
    }

    /// Somebody can have corrected the line on another device, or had the recording transcribed again.
    @Test func changesNothingInALineThatIsAnotherByNow() async throws {
        let transcript = try await read(misheard())
        let line = try firstLine(transcript)
        try server.answer(lines, 409, example: "error-transcript-changed")
        try server.answer("GET /v1/transcript", example: "transcript-corrected")
        let correcting = Correcting(transcript)
        #expect(await !correcting.correct(line, id: first, to: "Hello"))
        #expect(correcting.problem(with: .line(first))?.saysItChanged == true)
        #expect(try firstLine(transcript).text == right)
    }

    /// Whoever is typing sees what is there now, and only then can put their words in its place.
    @Test func replacesALineFromAnotherDeviceOnlyOnceItWasSeen() async throws {
        let transcript = try await read(misheard())
        let correcting = Correcting(transcript)
        correcting.open(try firstLine(transcript), id: first, at: 3)
        try server.answer(lines, 409, example: "error-transcript-changed")
        try server.answer("GET /v1/transcript", example: "transcript-corrected")
        #expect(await !correcting.save("Hello"))
        #expect(try sent() == [CorrectedLine(startMs: 0, number: 1, count: 1, was: heard, text: "Hello")])
        #expect(correcting.changedTo == right)

        try server.answer(lines, example: "transcript-corrected")
        #expect(await correcting.save("Hello"))
        #expect(try sent() == [CorrectedLine(startMs: 0, number: 1, count: 1, was: right, text: "Hello")])
        #expect(correcting.changedTo == nil)
    }

    /// The example with a line that starts as another does, and says this.
    private func twice(_ text: String) throws -> StandInServer.Answer {
        try answer("transcript-corrected") { answer in
            var transcript = answer["transcript"] as! [String: Any]
            var segments = transcript["segments"] as! [[String: Any]]
            segments.insert(segments[0].merging(["text": text, "heard": NSNull()]) { $1 }, at: 1)
            transcript["segments"] = segments
            answer["transcript"] = transcript
        }
    }

    /// Two people who talk at once can start together, and only one of the lines is what somebody is correcting.
    @Test func neverTakesALineForTheOtherThatStartsWithIt() async throws {
        let transcript = try await read(twice("Yes, notes"))
        let words = try words(of: transcript), ids = words.lineIDs
        #expect(Set(ids).count == words.segments.count)
        let together = [Transcript.LineID(startMs: 0, number: 1, count: 2), Transcript.LineID(startMs: 0, number: 2, count: 2)]
        try #require(Array(ids.prefix(2)) == together)
        try #require(words.segments[1].text == "Yes, notes")
        let correcting = Correcting(transcript)
        correcting.open(words.segments[1], id: ids[1], at: 1)
        try server.answer(lines, 409, example: "error-transcript-changed")
        try server.answer("GET /v1/transcript", twice("Yes, nodes"))
        #expect(await !correcting.save("Yes, knots"))
        #expect(correcting.problem(with: .line(ids[1]))?.saysItChanged == true)
        #expect(correcting.problem(with: .line(ids[0])) == nil)
        // What is open is still what was typed over, so saving again changes nothing either.
        #expect(correcting.changedTo == nil)
        #expect(await !correcting.save("Yes, knots"))
        #expect(try sent() == [CorrectedLine(startMs: 0, number: 2, count: 2, was: "Yes, notes", text: "Yes, knots")])

        try server.answer(lines, answer("transcript-corrected") {
            $0["same_words"] = ["words": [], "lines": [["start_ms": 9800, "number": 1, "count": 1, "was": "notes", "text": "nodes"]]]
        })
        #expect(await correcting.save("Yes, knots"))
        #expect(correcting.offer?.line == ids[1])
    }

    /// The first of two that start together by now is not the one that started alone, which every attempt is for.
    @Test func asksForTheLineAsItWasOpenedAlsoWhenAnotherStartsWithItByNow() async throws {
        let transcript = try await read(misheard())
        let correcting = Correcting(transcript)
        correcting.open(try firstLine(transcript), id: first, at: 3)
        try server.answer(lines, 409, example: "error-transcript-changed")
        try server.answer("GET /v1/transcript", twice("Yes, notes"))
        for _ in 1...2 {
            #expect(await !correcting.save("Hello"))
            #expect(try words(of: transcript).lineIDs.first?.count == 2)
            #expect(try sent() == [CorrectedLine(startMs: 0, number: 1, count: 1, was: heard, text: "Hello")])
            #expect(correcting.problem(with: .line(first))?.saysItChanged == true)
        }
    }

    /// The list of recordings has the title from here, and needs the one that another device gave meanwhile.
    @Test func tellsOfTheTitleThatComesAfterARefusal() async throws {
        let transcript = try await read(entitled("Monday"))
        #expect(transcript.lastChange == nil)
        let arrives = DispatchSemaphore(value: 0)
        guard case .json(let status, let tuesday) = try entitled("Tuesday") else { throw ServerError.notFound }
        try server.answer(title, 409, example: "error-title-changed")
        server.answer("GET /v1/transcript", .held(arrives, status, tuesday))
        let saving = Task { await Correcting(transcript).entitle("Breakfast") }
        // At once, because what the list asked for before can be older than this.
        try await wait { transcript.lastChange != nil }
        let refused = transcript.lastChange
        arrives.signal()
        #expect(await !saving.value)
        #expect(transcript.lastChange != refused)
        #expect(transcript.lastChange?.title == "Tuesday")
    }

    /// The model can have written the very title that somebody types, and the next one would take its place.
    @Test func savesATitleAlsoWhenTheModelHasTheSameByNow() async throws {
        let transcript = try await read(entitled("Monday"))
        let correcting = Correcting(transcript)
        correcting.openTitle()
        try server.answer(title, 409, example: "error-title-changed")
        let undone = try entitled("Tuesday", written: nil)
        server.answer("GET /v1/transcript", undone)
        #expect(await !correcting.save("Tuesday"))
        #expect(correcting.changedTo == "Tuesday")
        try server.answer(title, entitled("Tuesday"))
        #expect(await correcting.save("Tuesday"))
        #expect(server.requests.last { $0.line == title }?.json == ["was": NSNull(), "title": "Tuesday"])
    }

    @Test func replacesOrUndoesATitleFromAnotherDeviceOnlyOnceItWasSeen() async throws {
        let transcript = try await read(entitled("Monday"))
        let correcting = Correcting(transcript)
        func sent() -> [String: String?]? { server.requests.last { $0.line == title }?.json as? [String: String?] }
        correcting.openTitle()
        try server.answer(title, 409, example: "error-title-changed")
        try server.answer("GET /v1/transcript", entitled("Tuesday"))
        // The page can know it before whoever is typing does.
        let following = Task { await transcript.follow() }
        try await wait { transcript.summary?.title == "Tuesday" }
        following.cancel()
        await following.value
        #expect(await !correcting.save("Breakfast"))
        #expect(sent() == ["was": "Monday", "title": "Breakfast"])
        #expect(correcting.changedTo == "Tuesday")
        #expect(await !correcting.save("Breakfast"))
        #expect(sent() == ["was": "Tuesday", "title": "Breakfast"])
        correcting.opened = nil

        try server.answer("GET /v1/transcript", entitled("Wednesday"))
        #expect(await !correcting.entitle(nil))
        #expect(sent() == ["was": "Tuesday", "title": nil])
        #expect(correcting.problem(with: .title)?.saysItChanged == true)
        #expect(transcript.summary?.title == "Wednesday")
    }

    /// The server's id for a recording changes when its first page does.
    @Test func findsTheRecordingAgainUnderItsNewID() async throws {
        let transcript = try await read(misheard())
        let line = try firstLine(transcript)
        let renamed = try answer("transcript-corrected") { answer in
            answer["recording"] = (answer["recording"] as! [String: Any]).merging(["id": "another"]) { $1 }
        }
        server.answer("GET /v1/transcript", renamed)
        try server.answer(lines, 404, example: "error-not-found")
        let correcting = Correcting(transcript)
        #expect(await !correcting.correct(line, id: first, to: "Hello"))
        server.answer("PUT /v1/recordings/another/lines", renamed)
        #expect(await correcting.correct(line, id: first, to: "Hello"))
    }

    // MARK: After a part was deleted on another device

    /// What the server has under another id, for a recording that starts at the same page.
    private func another(through lastPage: Int, status: String = "ready") throws -> StandInServer.Answer {
        try answer("transcript-corrected") { answer in
            answer["recording"] = (answer["recording"] as! [String: Any]).merging(["id": "another", "last_page": lastPage]) { $1 }
            answer["transcript"] = (answer["transcript"] as! [String: Any]).merging(["status": status]) { $1 }
        }
    }

    /// The words that this iPhone kept, while the server is away.
    private func kept(hidden: @escaping @MainActor () -> DeletedPages = { DeletedPages() }) async throws -> RecordingTranscript {
        _ = try await read(misheard())
        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        let transcript = try opened(on: #require(connection), hidden: hidden)
        let following = Task { await transcript.follow() }
        try await wait { transcript.state != .loading }
        following.cancel()
        await following.value
        return transcript
    }

    private var written: [String] { server.requests.map(\.line).filter { !$0.hasPrefix("GET") && !$0.hasPrefix("POST") } }

    /// The review's case: a title that tells of the deleted end would have been kept for the pages before it.
    @Test(.needsUnlockedScreen, arguments: ["ready", "queued"])
    func writesNothingToWhatIsLeftOfARecording(status: String) async throws {
        let transcript = try await kept(), correcting = Correcting(transcript), line = try firstLine(transcript)
        correcting.openTitle()
        try server.answer("GET /v1/transcript", another(through: 104, status: status))
        #expect(await !correcting.save("Recording test with four reminders"))
        // Without words for what is left, the old ones stay, and saving them again must not get there either.
        #expect((correcting.opened == nil) == (status == "ready"))
        #expect(correcting.problem(with: .title)?.saysItChanged == (status == "ready" ? nil : true))
        if status == "queued" {
            #expect(await !correcting.save("Recording test with four reminders"))
            #expect(await !correcting.correct(line, id: first, to: right))
        }
        #expect(written == [])
    }

    /// The page asks by itself too, so this iPhone can know the id of what is left before somebody saves.
    @Test func writesNothingToWhatIsLeftThatThePageHeardOfFirst() async throws {
        let transcript = try await read(misheard()), correcting = Correcting(transcript)
        correcting.openTitle()
        try server.answer("GET /v1/transcript", another(through: 104, status: "queued"))
        let asked = server.requests.count
        let following = Task { await transcript.follow() }
        defer { following.cancel() }
        try await wait { server.requests.count > asked + 1 }
        try server.answer(title, 404, example: "error-not-found")
        #expect(await !correcting.save("Recording test with four reminders"))
        #expect(written == [title])
        #expect(correcting.problem(with: .title)?.saysItChanged == true)

        // Its own words have come, and the sheet has not closed yet.
        try server.answer("GET /v1/transcript", another(through: 104))
        try await wait { transcript.saidThrough == 104 }
        #expect(await !correcting.save("Recording test with four reminders"))
        #expect(written == [title])
        #expect(correcting.opened == nil)
    }

    @Test(.needsUnlockedScreen) func correctsARecordingThatHasGrownSinceItWasKept() async throws {
        let transcript = try await kept(), correcting = Correcting(transcript)
        correcting.openTitle()
        try server.answer("GET /v1/transcript", another(through: 120, status: "queued"))
        try server.answer("PUT /v1/recordings/another/title", another(through: 120))
        #expect(await correcting.save("Recording test with four reminders"))
        #expect(written == ["PUT /v1/recordings/another/title"])
    }

    @MainActor private final class Hidden { var pages = DeletedPages() }

    /// The answer to a correction, or to taking the other lines back, names words that somebody deleted meanwhile.
    @Test(.needsUnlockedScreen, arguments: [true, false], [true, false])
    func offersNothingOnceItsWordsAreGone(isStopped: Bool, takesBack: Bool) async throws {
        let transcript: RecordingTranscript, hidden = Hidden()
        transcript = try await kept(hidden: { hidden.pages })
        let correcting = Correcting(transcript), line = try firstLine(transcript)
        let offering = try answer("transcript-corrected") {
            $0["same_words"] = [
                "words": [["heard": "notes", "corrected": "nodes"]],
                "lines": [["start_ms": 9800, "number": 1, "count": 1, "was": "notes", "text": "nodes"]],
            ]
        }
        guard case .json(let status, let data) = offering else { throw ServerError.notFound }
        try server.answer("GET /v1/transcript", misheard())
        if takesBack {
            server.answer(lines, offering)
            #expect(await correcting.correct(line, id: first, to: right))
            try #require(correcting.offer != nil)
        }
        let arrives = DispatchSemaphore(value: 0), asked = server.requests.count
        server.answer(lines, .held(arrives, status, data))
        let saving = Task { takesBack ? await correcting.takeOffer() : await correcting.correct(line, id: first, to: right) }
        try await wait { server.requests.dropFirst(asked).contains { $0.line == lines } }
        if isStopped { correcting.stop() } else {
            hidden.pages = DeletedPages([Deletion(
                source: .init(deviceID: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123), pages: 107...108, askedAt: .now
            )])
        }
        arrives.signal()
        #expect(await saving.value)
        #expect(correcting.offer == nil)
        #expect(correcting.opened == nil)
    }

    /// - Parameter written: what the model called it, or nil if this is the model's title.
    /// - Parameter summary: what is different in it, besides its title.
    private func entitled(
        _ title: String, written: String? = "Recording test with three reminders", summary: [String: Any] = [:]
    ) throws -> StandInServer.Answer {
        try answer("transcript-corrected") { answer in
            answer["corrections"] = ["written_title": written ?? NSNull(), "unplaced": []] as [String: Any]
            answer["recording"] = (answer["recording"] as! [String: Any]).merging(["title": title]) { $1 }
            answer["summary"] = (answer["summary"] as! [String: Any]).merging(summary.merging(["title": title]) { $1 }) { $1 }
        }
    }

    /// Also on the screen while the model writes again, and after it was turned off.
    @Test func keepsTheTitleSomebodyGave() async throws {
        let transcript = try await read(answer("transcript-corrected") { $0["corrections"] = ["written_title": NSNull(), "unplaced": []] })
        let correcting = Correcting(transcript)
        try server.answer(title, entitled("Reminders for Friday"))
        #expect(await correcting.entitle(" Reminders for  Friday "))
        #expect(server.requests.last { $0.line == title }?.json == ["was": NSNull(), "title": "Reminders for Friday"])
        #expect(transcript.summary?.title == "Reminders for Friday")
        #expect(transcript.corrections?.writtenTitle == "Recording test with three reminders")

        // More pages arrived, so the text is taken away until the new one is written.
        try server.answer("GET /v1/transcript", entitled("Reminders for Friday", summary: ["summary": NSNull(), "action_items": []]))
        let asked = server.requests.count
        let following = Task { await transcript.follow() }
        try await wait { server.requests.count > asked + 1 }
        #expect(transcript.summary?.title == "Reminders for Friday")
        #expect(transcript.summary?.summary?.hasPrefix("A made-up recording") == true)
        following.cancel()
        await following.value

        // The model is turned off and the transcript made again, so nothing is written about it any more.
        try server.answer("GET /v1/transcript", answer("transcript-corrected") { answer in
            answer["recording"] = (answer["recording"] as! [String: Any]).merging(["title": "Reminders for Friday"]) { $1 }
            answer["summary"] = NSNull()
        })
        await transcript.follow()
        #expect(transcript.summary?.title == "Reminders for Friday")
        #expect(transcript.summary?.summary == nil)

        #expect(await correcting.entitle(nil))
        #expect(server.requests.last { $0.line == title }?.json == ["was": "Reminders for Friday", "title": NSNull()])
    }

    /// An answer that was on its way during the change is from before it.
    @Test func neverShowsTheOldWordsAgain() async throws {
        let transcript = try await read(misheard())
        let line = try firstLine(transcript)
        let arrives = DispatchSemaphore(value: 0)
        guard case .json(let status, let old) = try misheard() else { throw ServerError.notFound }
        server.answer("GET /v1/transcript", .held(arrives, status, old))
        let asked = server.requests.count
        let following = Task { await transcript.follow() }
        defer { following.cancel() }
        try await wait { server.requests.count > asked }

        try server.answer(lines, example: "transcript-corrected")
        #expect(await Correcting(transcript).correct(line, id: first, to: right))
        // Nothing newer comes after the old answer, or it would put the words right again before anybody looks.
        server.answer("GET /v1/transcript", .nothing)
        let corrected = server.requests.count
        arrives.signal()
        try await wait { server.requests.count > corrected }
        #expect(try firstLine(transcript).text == right)
    }

    /// The answer to one change can be from before the other, and arrive after it.
    @Test(arguments: [true, false])
    func showsALineAndANameThatAreChangedTogether(isLineLast: Bool) async throws {
        let transcript = try await read(misheard())
        let line = try firstLine(transcript)
        let speaker = Transcript.Speaker(number: 1, person: nil), nameSpeaker = "PUT \(Self.recording)/speakers/1"
        func named(_ change: (inout [String: Any]) -> Void = { _ in }) throws -> StandInServer.Answer {
            try answer("transcript-corrected") { answer in
                var transcript = answer["transcript"] as! [String: Any]
                transcript["speakers"] = [["number": 1, "person": ["id": "p1", "name": "Anna"]]]
                answer["transcript"] = transcript
                change(&answer)
            }
        }
        let arrives = DispatchSemaphore(value: 0)
        let before = try isLineLast ? answer("transcript-corrected") : named { answer in
            var transcript = answer["transcript"] as! [String: Any]
            var segments = transcript["segments"] as! [[String: Any]]
            segments[0]["text"] = heard
            transcript["segments"] = segments
            answer["transcript"] = transcript
        }
        guard case .json(let status, let data) = before else { throw ServerError.notFound }
        server.answer(isLineLast ? lines : nameSpeaker, .held(arrives, status, data))
        try server.answer(isLineLast ? nameSpeaker : lines, named())
        try server.answer("GET /v1/transcript", named())

        let correcting = Correcting(transcript)
        func correct() async -> Bool { await correcting.correct(line, id: first, to: right) }
        func name() async -> Bool { (try? await transcript.name(speaker, "Anna")) != nil }
        let late = Task { isLineLast ? await correct() : await name() }
        try await wait { server.requests.last?.line == (isLineLast ? lines : nameSpeaker) }
        #expect(isLineLast ? await name() : await correct())
        arrives.signal()
        #expect(await late.value)
        #expect(try firstLine(transcript).text == right)
        #expect(try words(of: transcript).speakers?.map { $0.person?.name } == ["Anna"])
    }

    /// Somebody's new name is written into every transcript that is kept.
    @Test(.needsUnlockedScreen) func aNewNameLeavesWhatWasCorrected() async throws {
        guard case .json(_, let data) = try answer("transcript-corrected") else { throw ServerError.notFound }
        let read = try JSONDecoder.server.decode(TranscriptAnswer.self, from: data)
        let anna = Person(id: "p1", name: "Anna")
        let spoken = Transcript(
            status: .ready, language: nil, engine: nil, model: nil, text: nil, again: nil, segments: read.transcript.segments,
            speakersStatus: .ready, speakers: [.init(number: 1, person: anna)], linesNamed: false
        )
        let key = RecordingKey(pendantId: 1, storageInstance: 1, firstPage: 1), cache = TranscriptCache(folder: folder)
        try await cache.save(.init(serverID: "s", lastPage: 1, transcript: spoken, corrections: read.corrections), for: key)
        await cache.replace(anna.id, with: Person(id: anna.id, name: "Ann"), from: "s")
        let kept = await cache.entry(for: key, from: "s")
        #expect(kept?.transcript.speakers?.map { $0.person?.name } == ["Ann"])
        #expect(kept?.corrections?.unplaced.map(\.corrected) == ["budget"])
    }

    @Test func removesACorrectionThatNoLongerFits() async throws {
        let transcript = try await read(answer("transcript-corrected"))
        let correction = try #require(transcript.corrections?.unplaced.first)
        #expect((correction.heard, correction.corrected, correction.startMs) == ("product", "budget", 9940))
        try server.answer("DELETE \(Self.recording)/corrections/\(correction.id)", answer("transcript-corrected") {
            $0["same_words"] = nil
            $0["corrections"] = ["written_title": NSNull(), "unplaced": []]
        })
        #expect(await Correcting(transcript).remove(correction))
        #expect(transcript.corrections?.unplaced == [])
    }

    /// An older server says nothing about corrections, and an older app kept nothing about them.
    @Test func readsWhatIsOlderThanCorrections() async throws {
        let transcript = try await read(answer("transcript") { answer in
            answer["corrections"] = nil
            var transcript = answer["transcript"] as! [String: Any]
            transcript["segments"] = (transcript["segments"] as! [[String: Any]]).map { $0.filter { $0.key != "heard" } }
            answer["transcript"] = transcript
        })
        #expect(transcript.corrections == nil)
        #expect(try firstLine(transcript).heard == nil)
        let kept = #"{"serverID":"s","lastPage":1,"transcript":{"status":"ready","segments":[{"startMs":0,"endMs":1,"text":"a","words":[]}]}}"#
        #expect(try JSONDecoder().decode(TranscriptCache.Entry.self, from: Data(kept.utf8)).corrections == nil)
    }
}

/// DESIGN.md: "Return saves", and what the server would refuse can't be typed.
struct TypingCorrectionTests {
    private func typed(_ new: String, after old: String, title: Bool = false) throws -> (text: String, isDone: Bool) {
        let line = Transcript.Segment(startMs: 0, endMs: 1, text: old, words: [], heard: nil, speaker: nil)
        return Correcting.typed(new, after: old, in: title ? .title(old, was: nil) : .line(line, id: .init(startMs: 0, number: 1, count: 1), word: nil))
    }

    @Test(arguments: ["Call Anna\n", "Call\n", "\nCall Anna", "Call \nna"])
    func returnSavesTheWordsThatWereThere(_ new: String) throws {
        #expect(try typed(new, after: "Call Anna") == ("Call Anna", true))
    }

    @Test func linesFromElsewhereBecomeOneLine() throws {
        #expect(try typed("Call Anna\nabout\nthe lease", after: "Call Anna") == ("Call Anna about the lease", false))
        #expect(try typed("Call Bo\nand Anna", after: "Call Anna") == ("Call Bo and Anna", false))
    }

    /// The server counts code points, of which this flag has two.
    @Test func aTitleEndsWhereTheServerWouldRefuseIt() throws {
        let full = String(repeating: "a", count: 199)
        #expect(try typed(full + "bc", after: full, title: true).text == full + "b")
        #expect(try typed(full + "🇦🇹", after: full, title: true).text.unicodeScalars.count == 200)
        #expect(try typed(full + "bc", after: full).text == full + "bc")
    }
}

struct MisheardWordsTests {
    private struct Case: Decodable {
        let text: String
        let heard: [[String]]
    }

    private func segment(_ text: String, heard: String? = nil, words: [String] = []) throws -> Transcript.Segment {
        let line: [String: Any] = [
            "start_ms": 0, "end_ms": 1, "text": text, "heard": heard ?? NSNull(),
            "words": words.map { ["w": $0, "s": 0, "e": 1, "p": 1] as [String: Any] },
        ]
        return try JSONDecoder.server.decode(Transcript.Segment.self, from: JSONSerialization.data(withJSONObject: line))
    }

    /// The web app reads the same cases, so both name the same words.
    @Test func namesOnlyTheWordsThatWereWrong() throws {
        let file = URL(filePath: #filePath).appending(path: "../../../../contracts/misheard-cases.json").standardized
        let cases = try JSONDecoder().decode([Case].self, from: Data(contentsOf: file))
        #expect(!cases.isEmpty)
        for one in cases {
            for heard in one.heard { #expect(try segment(one.text, heard: heard[0]).misheard == heard[1]) }
        }
        #expect(try segment("Call Anna").misheard == nil)
    }

    /// The word that was pressed is typed over, and the comma after it stays.
    @Test func findsAPressedWordWithoutTheSignsAroundIt() throws {
        let line = try segment("He said “lease, twice” - for 5 €", words: ["He", "said", "“lease,", "twice”", "missing", "-"])
        #expect((0..<7).map { line.spelling(ofWord: $0).map { String(line.text[$0]) } } == ["He", "said", "lease", "twice", nil, "-", nil])
    }
}
