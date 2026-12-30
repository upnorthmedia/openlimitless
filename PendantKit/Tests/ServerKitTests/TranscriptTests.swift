import Foundation
import PendantKit
import Testing
@testable import ServerKit
import TestSupport

// The intent is the first version's "Transcripts and search" on the iPhone, in the states DESIGN.md
// names. Every answer is an example from docs/api.

private let key = RecordingKey(pendantId: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123, firstPage: 100)
/// The last page in the transcript example.
private let lastPage = 108

@MainActor @discardableResult
func pairedConnection(to server: StandInServer, storage: StandInStorage = StandInStorage()) async throws -> ServerConnection {
    try server.answer("POST /v1/pair", 201, example: "pair-response")
    let connection = ServerConnection(storage: storage, deviceName: "iPhone", appVersion: "0.1", session: server.session)
    try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw"))
    return connection
}

@MainActor
func wait(until condition: () -> Bool) async throws {
    for _ in 0..<500 where !condition() { try await Task.sleep(for: .milliseconds(10)) }
    #expect(condition())
}

@MainActor
final class RecordingTranscriptTests {
    private let server = StandInServer()
    private let folder = Scratch.run.folder()

    deinit { try? FileManager.default.removeItem(at: folder) }

    private func transcript(
        on connection: ServerConnection, lastPage: Int = lastPage, hidden: @escaping @MainActor () -> DeletedPages = { .init() }
    ) -> RecordingTranscript {
        RecordingTranscript(
            of: key, lastPage: lastPage, connection: connection, cache: TranscriptCache(folder: folder),
            hidden: hidden, retryDelay: .milliseconds(10), laterDelay: .milliseconds(10)
        )
    }

    private func text(_ transcript: RecordingTranscript) -> String? {
        if case .ready(let words) = transcript.state { words.text } else { nil }
    }

    @Test(.needsUnlockedScreen) func readsAFetchedTranscriptWhileTheServerIsAway() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        await transcript(on: connection).follow()
        #expect(server.requests.last?.query == "first_page=100&pendant_id=17293822569102707538&storage_instance=1733774400123")

        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        let later = transcript(on: connection)
        // Unlike a `Task`, this has ended when the test returns and its server closes the session.
        // A request made after that would end the whole run.
        async let _ = later.follow()
        try await wait { connection.reach == .failed(.notReachable) }
        #expect(text(later)?.contains("call the dentist") == true)
        #expect(later.summary?.title == "Test recording and three reminders")
        #expect(later.summary?.actionItems.map(\.startMs) == [7320, 8280, 9600])
        #expect(!later.isMissingTheEnd)
    }

    @MainActor private final class Hidden { var pages = DeletedPages() }

    /// What is left of a recording whose last pages are deleted keeps its first page, by which its words are found.
    @Test(.needsUnlockedScreen) func wordsOfAPartThatWasDeletedAreShownNeitherFromThisIPhoneNorFromALateAnswer() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        let hidden = Hidden()
        let open = transcript(on: connection, lastPage: 106, hidden: { hidden.pages })
        await open.follow()
        #expect(text(open) != nil && open.summary != nil)

        hidden.pages = DeletedPages([Deletion(
            source: .init(deviceID: key.pendantId, storageInstance: key.storageInstance), pages: 107...108, askedAt: .now
        )])
        #expect(open.state == .notReady && open.summary == nil && open.isOutdated)
        // Saved on this iPhone, and then what the server said before it heard.
        let later = transcript(on: connection, lastPage: 106, hidden: { hidden.pages })
        let asked = server.requests.count
        async let _ = later.follow()
        try await wait { server.requests.count >= asked + 2 }
        #expect(later.state == .notReady && later.summary == nil)

        try server.answer("GET /v1/transcript", transcript(through: 106))
        try await wait { text(later) != nil && later.summary != nil }
        #expect(!later.isOutdated && !later.isMissingTheEnd)
    }

    /// Somebody deleted its last pages elsewhere, and the server's words for what is left come before this
    /// iPhone has heard of that.
    @Test(.needsUnlockedScreen) func aSummaryOfMorePagesIsNotKeptForWhatIsLeft() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        await transcript(on: connection, lastPage: 106).follow()

        let hidden = Hidden()
        try server.answer("GET /v1/transcript", transcript(with: queued, through: 106))
        for _ in ["open", "opened again"] {
            let transcript = transcript(on: connection, lastPage: 106, hidden: { hidden.pages })
            let asked = server.requests.count
            async let _ = transcript.follow()
            try await wait { server.requests.count > asked + 1 }
            #expect(text(transcript) != nil && transcript.summary?.title == nil)
            hidden.pages = DeletedPages([Deletion(
                source: .init(deviceID: key.pendantId, storageInstance: key.storageInstance), pages: 107...108, askedAt: .now
            )])
            #expect(text(transcript) != nil && transcript.summary?.title == nil)
        }
    }

    /// The transcript example, with something else as its summary, which is where the recording's title is from, or
    /// made from fewer pages.
    private func transcript(with summary: String? = nil, through lastPage: Int = lastPage) throws -> StandInServer.Answer {
        var answer = try #require(JSONSerialization.jsonObject(with: example("transcript")) as? [String: Any])
        var recording = try #require(answer["recording"] as? [String: Any])
        recording["last_page"] = lastPage
        if let summary {
            let summary = try JSONSerialization.jsonObject(with: Data(summary.utf8), options: .fragmentsAllowed)
            recording["title"] = (summary as? [String: Any])?["title"] ?? NSNull()
            answer["summary"] = summary
        }
        answer["recording"] = recording
        return try .json(200, JSONSerialization.data(withJSONObject: answer))
    }

    private let queued = #"{"status":"queued","title":null,"summary":null,"action_items":[],"provider":null,"model":null,"error":null}"#

    /// The plan's "Chapters": what this iPhone kept, and a server that was not updated yet, have none.
    @Test func readsASummaryWithAndWithoutChapters() throws {
        func chapters(_ part: String) throws -> [Summary.Chapter]? {
            let json = #"{"status":"ready","title":"A drive","summary":"A drive.","action_items":[]"# + part + "}"
            return try JSONDecoder.server.decode(Summary.self, from: Data(json.utf8)).chapters
        }
        #expect(try chapters("") == nil)
        let written = try chapters(#","chapters":[{"title":"Dinner","start_ms":6840000,"said_at":"2026-12-24T23:48:00Z"}]"#)
        #expect(written?.map(\.title) == ["Dinner"])
        #expect(written?.map(\.startMs) == [6_840_000])
    }

    /// The words come first, and the model writes about them minutes later.
    @Test func picksUpASummaryThatIsWrittenLater() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", transcript(with: queued))
        let transcript = transcript(on: connection)
        let following = Task { await transcript.follow() }
        try await wait { text(transcript) != nil }
        #expect(transcript.summary?.title == nil)
        try server.answer("GET /v1/transcript", example: "transcript")
        await following.value
        #expect(transcript.summary?.title == "Test recording and three reminders")
    }

    /// A summary is written again whenever its transcript changes.
    @Test(.needsUnlockedScreen) func keepsTheSummaryItHasWhileANewOneIsWritten() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        await transcript(on: connection).follow()

        try server.answer("GET /v1/transcript", transcript(with: queued))
        let asked = server.requests.count
        let transcript = transcript(on: connection)
        async let _ = transcript.follow()
        try await wait { server.requests.count > asked + 1 }
        #expect(transcript.summary?.title == "Test recording and three reminders")
    }

    @Test func asksOnceWhenNobodyChoseAModel() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", transcript(with: "null"))
        let transcript = transcript(on: connection)
        var isDone = false
        let following = Task {
            await transcript.follow()
            isDone = true
        }
        defer { following.cancel() }
        try await wait { isDone }
        #expect(text(transcript)?.contains("call the dentist") == true)
        #expect(transcript.summary == nil)
        #expect(server.requests.filter { $0.line == "GET /v1/transcript" }.count == 1)
    }

    @Test func waitsForATranscriptTheServerDoesNotHaveYet() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", 404, example: "error-not-found")
        let transcript = transcript(on: connection)
        let following = Task { await transcript.follow() }
        try await wait { transcript.state == .notReady }

        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        try await wait { transcript.state == .unavailable(.notReachable) }
        try server.answer("GET /v1/transcript", example: "transcript-queued")
        try await wait { transcript.state == .notReady }
        try server.answer("GET /v1/transcript", example: "transcript")
        await following.value
        #expect(text(transcript)?.contains("call the dentist") == true)
    }

    @Test func saysWhenTheServerGaveUp() async throws {
        let connection = try await pairedConnection(to: server)
        server.answer("GET /v1/transcript", .json(200, try example("transcript-failed")))
        let transcript = transcript(on: connection)
        await transcript.follow()
        #expect(transcript.state == .failed)
    }

    @Test func keepsTheWordsItHasWhileTheRestIsTranscribed() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        let transcript = transcript(on: connection, lastPage: lastPage + 1)
        let following = Task { await transcript.follow() }
        try await wait { transcript.isMissingTheEnd }

        try server.answer("GET /v1/transcript", example: "transcript-queued")
        let asked = server.requests.count
        try await wait { server.requests.count > asked + 1 }
        #expect(text(transcript)?.contains("call the dentist") == true)

        let whole = String(decoding: try example("transcript"), as: UTF8.self)
            .replacing(#""last_page": 108"#, with: #""last_page": 109"#)
        server.answer("GET /v1/transcript", .json(200, Data(whole.utf8)))
        await following.value
        #expect(!transcript.isMissingTheEnd)
    }

    /// The route in docs/api for the recording of the examples.
    private static let again = "POST /v1/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4/transcript"

    /// The intent of this and the next two is that a person can ask for a recording's transcript
    /// again, and that the old one stays until the new one is ready.
    @Test func keepsTheOldTranscriptUntilTheNewOneIsReady() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        let transcript = transcript(on: connection)
        await transcript.follow()
        try server.answer(Self.again, 202, example: "transcript-again")
        try await transcript.askAgain()
        #expect(server.requests.last?.line == Self.again)
        #expect(transcript.timesAskedAgain == 1)

        try server.answer("GET /v1/transcript", example: "transcript-again")
        let following = Task { await transcript.follow() }
        let asked = server.requests.count
        try await wait { server.requests.count > asked + 1 }
        #expect(text(transcript)?.contains("call the dentist") == true)
        guard case .ready(let old) = transcript.state else { throw ServerError.notFound }
        #expect(old.isBeingReplaced)

        let new = String(decoding: try example("transcript"), as: UTF8.self).replacing("call the dentist", with: "call Dr. Tavrin")
        server.answer("GET /v1/transcript", .json(200, Data(new.utf8)))
        await following.value
        #expect(text(transcript)?.contains("call Dr. Tavrin") == true)
    }

    @Test func keepsTheOldTranscriptWhenThereIsNoNewOne() async throws {
        let connection = try await pairedConnection(to: server)
        let failed = String(decoding: try example("transcript-again"), as: UTF8.self)
            .replacing(#""again": "queued""#, with: #""again": "failed""#)
        server.answer("GET /v1/transcript", .json(200, Data(failed.utf8)))
        let transcript = transcript(on: connection)
        await transcript.follow()
        guard case .ready(let old) = transcript.state else { throw ServerError.notFound }
        #expect(old.again == .failed)
        #expect(old.text?.contains("call the dentist") == true)
    }

    @Test func waitsAgainForOneTheServerHadGivenUpOn() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript-failed")
        let transcript = transcript(on: connection)
        await transcript.follow()
        try server.answer("POST /v1/recordings/019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77/transcript", 202, example: "transcript-queued")
        try await transcript.askAgain()
        #expect(transcript.state == .notReady)
    }

    @Test(.needsUnlockedScreen) func showsNothingSavedFromAnotherServer() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/transcript", example: "transcript")
        await transcript(on: connection).follow()
        let cache = TranscriptCache(folder: folder)
        #expect(await cache.entry(for: key, from: "another server") == nil)

        let id = try #require(connection.serverID)
        try await cache.removeAll(except: id)
        #expect(await cache.entry(for: key, from: id) != nil)
        try await cache.removeAll(except: "another server")
        #expect(await cache.entry(for: key, from: id) == nil)
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path) == [])
    }

    /// One server's words must not be shown or kept as another's.
    @Test func dropsAnAnswerFromTheServerItLeft() async throws {
        let connection = try await pairedConnection(to: server)
        let left = try #require(connection.serverID)
        let arrives = DispatchSemaphore(value: 0)
        server.answer("GET /v1/transcript", .held(arrives, 200, try example("transcript")))
        let transcript = transcript(on: connection)
        async let _ = transcript.follow()
        try await wait { server.requests.last?.line == "GET /v1/transcript" }

        let other = StandInServer()
        let answer = String(decoding: try example("pair-response"), as: UTF8.self).replacing(left, with: "another server")
        other.answer("POST /v1/pair", .json(201, Data(answer.utf8)))
        try other.answer("GET /v1/transcript", example: "transcript-queued")
        try await connection.pair(with: PairingLink(address: other.address, code: "Kx_7-Qw"))
        arrives.signal()
        try await wait { transcript.state != .loading }
        #expect(transcript.state == .notReady)
        #expect(await TranscriptCache(folder: folder).entry(for: key, from: "another server") == nil)
    }

    /// Before the iPhone is first unlocked after a restart, nothing says the server refused it.
    @Test func waitsForAPairingItCannotReadYet() async throws {
        let storage = StandInStorage()
        try await pairedConnection(to: server, storage: storage)
        try server.answer("GET /v1/transcript", example: "transcript")
        storage.isLocked = true
        let connection = ServerConnection(storage: storage, deviceName: "iPhone", appVersion: "0.1", session: server.session)
        let transcript = transcript(on: connection)
        let following = Task { await transcript.follow() }
        try await wait { transcript.state == .unavailable(.pairingUnreadable) }
        storage.isLocked = false
        await following.value
        #expect(text(transcript)?.contains("call the dentist") == true)
    }
}

struct TranscriptWordsTests {
    private func segments() throws -> [Transcript.Segment] {
        try JSONDecoder.server.decode(TranscriptAnswer.self, from: example("transcript")).transcript.segments
    }

    /// "dentist," is said from 8680 to 8980 ms in the second line, and "and" starts at 9460.
    @Test func findsTheWordBeingSaid() throws {
        let segments = try segments()
        let line = segments[1]
        func word(at milliseconds: Int) -> String? { line.word(at: milliseconds).map { line.words[$0].text } }
        #expect(word(at: 8679) == "the")
        #expect(word(at: 8680) == "dentist,")
        #expect(word(at: 8979) == "dentist,")
        #expect(word(at: 8980) == nil)
        #expect(word(at: 9460) == "and")
    }

    /// Whisper can give a short word the same start and end, and search then answers with both. The
    /// next word can start at that time too. A search by meaning answers with the whole segment.
    @Test(arguments: [(600, 600, ["call"]), (600, 900, ["dentist"]), (600, 1200, ["call", "dentist", "today"])])
    func matchesAWordWithoutLength(start: Int, end: Int, expected: [String]) throws {
        let line = #"""
            {"start_ms":600,"end_ms":1200,"text":"call dentist today","words":[{"w":"call","s":600,"e":600,"p":1},
            {"w":"dentist","s":600,"e":900,"p":1},{"w":"today","s":900,"e":1200,"p":1}]}
            """#
        let segment = try JSONDecoder.server.decode(Transcript.Segment.self, from: Data(line.utf8))
        let found = SearchAnswer.Match(startMs: start, endMs: end, saidAt: nil, text: "")
        #expect(segment.words.filter { segment.isPart($0, of: found) }.map(\.text) == expected)
    }

    @Test(arguments: [
        ("Call the Dentist, not the dentists.", "dentist,", ["Dentist,"]),
        ("今日、歯医者、明日", "歯医者", ["歯医者、"]),
        ("歯医者に電話", " 歯医者", ["歯医者"]),
        ("the end", " - ", []),
    ])
    func marksTheWordsThatWereFound(snippet: String, match: String, expected: [String]) throws {
        let example = try JSONDecoder.server.decode(SearchAnswer.self, from: example("search")).results[0]
        let found = SearchAnswer.Match(startMs: 0, endMs: 300, saidAt: nil, text: match)
        let answer = SearchAnswer.Result(recording: example.recording, snippet: snippet, matches: [found], missingWord: nil)
        #expect(answer.snippetMatches.map { String(snippet[$0]) } == expected)
    }

    /// DESIGN.md: a found recording says "Said 4 times" when the answer can tell.
    @Test(arguments: [
        ("van", ["van", "Van,", "van."], 3),
        (" Van? ", ["van"], 1),
        // Two words are two matches each time, and a place that was found by its meaning is a whole line.
        ("the van", ["the", "van"], nil),
        ("van", ["We need to book the van."], nil),
        ("van", [], nil),
    ] as [(String, [String], Int?)])
    func countsHowOftenAWordWasSaid(query: String, matches: [String], times: Int?) throws {
        let recording = try JSONDecoder.server.decode(SearchAnswer.self, from: example("search")).results[0].recording
        func said(_ words: [String]) -> Int? {
            let matches = words.map { SearchAnswer.Match(startMs: 0, endMs: 300, saidAt: nil, text: $0) }
            return SearchAnswer.Result(recording: recording, snippet: "", matches: matches, missingWord: nil).timesSaid(query)
        }
        #expect(said(matches) == times)
        // The server lists no more than 100.
        #expect(said(Array(repeating: "van", count: 100)) == nil)
    }

    @Test func staysOnALineThroughAPause() async throws {
        let transcript = try JSONDecoder.server.decode(TranscriptAnswer.self, from: example("transcript")).transcript
        #expect(transcript.line(at: 0) == 0)
        #expect(transcript.line(at: 9000) == 1)
        #expect(transcript.line(at: 11700) == 2)
    }

    /// Two people at once, who say a word every 100 ms: she agrees while he goes on.
    private func atOnce() throws -> Transcript {
        let said = [(0, "I have to call the plumber"), (200, "yes yes"), (420, "he"), (900, "Good")].map { start, text in
            let words = text.split(separator: " ").enumerated().map { place, word in
                #"{"w":"\#(word)","s":\#(start + place * 100),"e":\#(start + place * 100 + 100),"p":1}"#
            }
            let times = #""start_ms":\#(start),"end_ms":\#(start + words.count * 100)"#
            return #"{\#(times),"text":"\#(text)","words":[\#(words.joined(separator: ","))]}"#
        }
        let json = #"{"status":"ready","language":"en","text":"","segments":[\#(said.joined(separator: ","))]}"#
        return try JSONDecoder.server.decode(Transcript.self, from: Data(json.utf8))
    }

    @Test(arguments: [(100, 0), (200, 1), (399, 1), (400, 0), (420, 2), (520, 0), (899, 0), (900, 3), (5000, 3)])
    func followsWhoGoesOnTalkingOnceTheOtherOneIsDone(milliseconds: Int, line: Int) throws {
        #expect(try atOnce().line(at: milliseconds) == line)
    }

    /// DESIGN.md: a found word is marked. What somebody else says meanwhile wasn't found.
    @Test(arguments: [
        (200, 300, "yes", [1]),
        (300, 400, "call", [0]),
        // Another line is a part of that word.
        (400, 500, "the", [0]),
        // Found by its meaning.
        (0, 600, "I have to call the plumber", [0]),
        // An answer can quote more than one line.
        (500, 1000, "I have to call the plumber Good", [0, 3]),
        // Corrected since.
        (910, 990, "Bad", [3]),
    ])
    func findsAMatchOnlyInTheLineThatSaysIt(start: Int, end: Int, text: String, lines: [Int]) throws {
        let found = try atOnce().byLine([SearchAnswer.Match(startMs: start, endMs: end, saidAt: nil, text: text)])
        #expect(found.indices.filter { !found[$0].isEmpty } == lines)
    }

    @Test func placesEveryWordInItsLine() throws {
        for segment in try segments() {
            let placed = segment.wordRanges.map { $0.map { String(segment.text[$0]) } }
            #expect(placed == segment.words.map(\.text))
            // The "is" in "this is a" isn't the end of "this".
            let ranges = segment.wordRanges.compactMap(\.self)
            #expect(zip(ranges, ranges.dropFirst()).allSatisfy { $0.upperBound <= $1.lowerBound })
        }
    }

    /// The same words can come without spaces between them, and with a word the text leaves out.
    @Test func keepsTheSpacingOfTheText() throws {
        let json = #"{"start_ms":0,"end_ms":900,"text":"歯医者に電話","words":[{"w":" 歯医者","s":0,"e":300,"p":1},{"w":"え","s":300,"e":400,"p":1},{"w":"に","s":400,"e":500,"p":1},{"w":"電話","s":500,"e":900,"p":1}]}"#
        let segment = try JSONDecoder.server.decode(Transcript.Segment.self, from: Data(json.utf8))
        #expect(segment.wordRanges.map { $0.map { String(segment.text[$0]) } } == ["歯医者", nil, "に", "電話"])
    }
}

@MainActor
struct RecordingSearchTests {
    private let server = StandInServer()
    private let search = RecordingSearch(typingPause: .zero, retryDelay: .milliseconds(10))

    @Test func findsWhereTheWordWasSaid() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/search", example: "search")
        search.text = " dentist "
        await search.run(on: connection, recordings: { [key] })
        #expect(server.requests.last?.query == "limit=100&q=dentist")
        guard case .found(let results) = search.state else { throw ServerError.notFound }
        #expect(results.map(\.recording.key) == [key])
        #expect(results.first?.matches.first?.startMs == 8680)
        #expect(search.isUpToDate)
    }

    /// Somebody corrected the word while the recording was open, so nothing in it is marked any more, until they undo it.
    @Test func saysWhereTheWordsAreNow() async throws {
        let connection = try await pairedConnection(to: server)
        search.text = "dentist"
        #expect(search.matches(in: key) == nil)
        try server.answer("GET /v1/search", example: "search")
        await search.run(on: connection, recordings: { [key] })
        #expect(search.matches(in: key)?.map(\.startMs) == [8680])

        server.answer("GET /v1/search", .json(200, Data(#"{"restore_id":"r","query":"dentist","results":[]}"#.utf8)))
        await search.run(on: connection, recordings: { [key] })
        #expect(search.matches(in: key)?.isEmpty == true)
    }

    /// The ask: when one word of several doesn't match, show the recordings with the others, and say
    /// which word wasn't found.
    @Test func showsWhatLacksOneWordAndSaysWhich() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/search", example: "search-partial")
        search.text = "Kaitlyn real"
        await search.run(on: connection, recordings: { [key] })
        guard case .found(let results) = search.state else { throw ServerError.notFound }
        #expect(results.map(\.recording.key) == [key])
        #expect(results.map(\.missingWord) == ["Kaitlyn"])
    }

    /// The API takes 500 code points. This "é" is two of them.
    @Test func asksForNoMoreThanTheServerTakes() {
        search.text = String(repeating: "a", count: 499) + "e\u{301}"
        #expect(search.query.unicodeScalars.count == 500)
    }

    /// DESIGN.md: "Otherwise 'No results' would claim more than the app knows."
    @Test func countsTheRecordingsItCouldNotSearch() async throws {
        let connection = try await pairedConnection(to: server)
        server.answer("GET /v1/search", .json(200, Data(#"{"restore_id":"r","query":"zebra","results":[]}"#.utf8)))
        // One is ready and one is queued.
        try server.answer("GET /v1/recordings", example: "recordings")
        search.text = "zebra"
        let queued = RecordingKey(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: 3)
        let onlyOnThisPhone = RecordingKey(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: 500)
        await search.run(on: connection, recordings: { [key, queued, onlyOnThisPhone] })
        guard case .nothing("zebra", let untranscribed) = search.state else { throw ServerError.notFound }
        #expect(untranscribed == 2)
    }

    @Test func searchesAgainOnceTheServerIsBack() async throws {
        let connection = try await pairedConnection(to: server)
        search.text = "dentist"
        let running = Task { await search.run(on: connection, recordings: { [] }) }
        try await wait { if case .failed(.notReachable) = search.state { true } else { false } }
        try server.answer("GET /v1/search", example: "search")
        await running.value
        guard case .found = search.state else { throw ServerError.notFound }
    }

    /// A sync can add a recording while the server is away.
    @Test func countsARecordingAddedWhileItWaited() async throws {
        let connection = try await pairedConnection(to: server)
        search.text = "zebra"
        var recordings: Set = [key]
        let running = Task { await search.run(on: connection, recordings: { recordings }) }
        try await wait { if case .failed(.notReachable) = search.state { true } else { false } }
        recordings.insert(RecordingKey(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: 500))
        try server.answer("GET /v1/recordings", example: "recordings")
        server.answer("GET /v1/search", .json(200, Data(#"{"restore_id":"r","query":"zebra","results":[]}"#.utf8)))
        await running.value
        guard case .nothing("zebra", let untranscribed) = search.state else { throw ServerError.notFound }
        #expect(untranscribed == 1)
    }
}

/// The intent is ROADMAP.md's "Ask your recordings, with links to the exact moment".
@MainActor
struct RecordingQuestionTests {
    private let server = StandInServer()
    private let question = RecordingQuestion("What did I want to do about my teeth?")

    /// Its language model runs on the person's own computers, so the app has nothing to ask first.
    init() throws { try server.answer("GET /v1/me", example: "session-response") }

    @Test func readsTheAnswerAndWhereItWasSaid() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("POST /v1/ask", example: "ask")
        await question.ask(on: connection).value
        #expect(try server.requests.last?.json == JSONSerialization.jsonObject(with: example("ask-request")) as? NSDictionary)
        guard case .answered(let claims) = question.state else { throw ServerError.notFound }
        #expect(claims.map(\.text) == ["You wanted to call the dentist."])
        let citation = try #require(claims.first?.citations.first)
        #expect(citation.recording.key == key)
        #expect(citation.match.startMs == 8280)
        // Coming back to the page asks nothing again.
        let asked = server.requests.count
        await question.ask(on: connection).value
        #expect(server.requests.count == asked)
    }

    /// The owner's ask: words show the actual time they were said, "6:15pm". Here 4 minutes of quiet came
    /// before them, which the audio leaves out.
    @Test(arguments: [("2026-12-24T15:08:13Z", "2026-12-24T15:08:13Z"), (nil, "2026-12-24T15:04:13Z")])
    func saysWhenAMomentOnlyOnTheServerWasSaid(saidAt: String?, shown: String) async throws {
        let connection = try await pairedConnection(to: server)
        var answer = String(decoding: try example("ask"), as: UTF8.self)
        // A server older than these times leaves them out.
        answer.replace(#""said_at": "2026-12-24T15:04:13Z","#, with: saidAt.map { #""said_at": "\#($0)","# } ?? "")
        server.answer("POST /v1/ask", .json(200, Data(answer.utf8)))
        await question.ask(on: connection).value
        guard case .answered(let claims) = question.state else { throw ServerError.notFound }
        let citation = try #require(claims.first?.citations.first)
        let date = try #require(citation.recording.date(at: citation.match.startMs, saidAt: citation.match.saidAt))
        // Times are shown to the minute.
        #expect(abs(date.timeIntervalSince(try Date(shown, strategy: .iso8601))) < 1)
    }

    /// Leaving the page for another screen of the menu and coming back must not bill for it twice.
    @Test func asksOnceWhileTheAnswerIsOnItsWay() async throws {
        let connection = try await pairedConnection(to: server)
        let answered = DispatchSemaphore(value: 0)
        server.answer("POST /v1/ask", .held(answered, 200, try example("ask")))
        let asking = question.ask(on: connection)
        try await wait { server.requests.last?.line == "POST /v1/ask" }
        question.ask(on: connection)
        #expect(question.state == .asking)
        answered.signal()
        await asking.value
        guard case .answered = question.state else { throw ServerError.notFound }
        #expect(server.requests.count { $0.line == "POST /v1/ask" } == 1)
    }

    /// Its first answer came while this iPhone was connected to nothing, and was dropped.
    @Test func asksAgainAfterDisconnectingAndConnectingAgain() async throws {
        let connection = try await pairedConnection(to: server)
        let answered = DispatchSemaphore(value: 0)
        server.answer("POST /v1/ask", .held(answered, 200, try example("ask")))
        let asking = question.ask(on: connection)
        try await wait { server.requests.last?.line == "POST /v1/ask" }
        try connection.disconnect()
        answered.signal()
        await asking.value
        #expect(question.state == .asking)
        try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw"))
        try server.answer("POST /v1/ask", example: "ask")
        await question.ask(on: connection).value
        guard case .answered = question.state else { throw ServerError.notFound }
    }

    /// App Review guideline 5.1.2(i): personal data goes to a company's AI only after a clear yes.
    /// The words the server sends by itself are not this app's to stop.
    @Test func sendsNoQuestionToACompanyWithoutAYes() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/me", example: "me")
        try server.answer("POST /v1/ask", example: "ask")
        for _ in 1...2 {
            await question.ask(on: connection).value
            #expect(question.state == .needsPermission(host: "api.openai.com"))
        }
        #expect(questionsSent == 0)
        connection.allowQuestions(to: "api.openai.com")
        await question.ask(on: connection).value
        guard case .answered = question.state else { throw ServerError.notFound }
        // The yes counts for the next question too.
        let next = RecordingQuestion("When is the dentist open?")
        await next.ask(on: connection).value
        #expect(questionsSent == 2)
        // Until it is taken back.
        try connection.stopQuestions()
        let last = RecordingQuestion("Who is my dentist?")
        await last.ask(on: connection).value
        #expect(last.state == .needsPermission(host: "api.openai.com"))
        #expect(questionsSent == 2)
    }

    @Test func aYesToOneCompanyIsNotOneToAnother() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/me", example: "me")
        connection.allowQuestions(to: "api.openai.com")
        let me = String(decoding: try example("me"), as: UTF8.self).replacing("api.openai.com", with: "openrouter.ai")
        server.answer("GET /v1/me", .json(200, Data(me.utf8)))
        await question.ask(on: connection).value
        #expect(question.state == .needsPermission(host: "openrouter.ai"))
        #expect(questionsSent == 0)
    }

    /// A server from before it said who gets the words could send them to anyone.
    @Test func sendsNoQuestionWhenTheServerDoesNotSayWhoGetsIt() async throws {
        let connection = try await pairedConnection(to: server)
        var me = try #require(JSONSerialization.jsonObject(with: example("me")) as? [String: Any])
        me["language_model"] = nil
        server.answer("GET /v1/me", .json(200, try JSONSerialization.data(withJSONObject: me)))
        await question.ask(on: connection).value
        #expect(question.state == .failed(.doesNotSayWhoGetsWords))
        #expect(questionsSent == 0)
    }

    /// While the server says who gets the question, the person connects to another one. That one may use a company.
    @Test func sendsNoQuestionToAServerThatTookTheFirstOnesPlace() async throws {
        let connection = try await pairedConnection(to: server)
        let answered = DispatchSemaphore(value: 0)
        server.answer("GET /v1/me", .held(answered, 200, try example("session-response")))
        let asking = question.ask(on: connection)
        try await wait { server.requests.last?.line == "GET /v1/me" }
        let serverID = try #require(connection.serverID)
        let other = String(decoding: try example("pair-response"), as: UTF8.self)
            .replacing(serverID, with: "another-server").replacing("p3Vt0b9h", with: "n3w0b9hQ")
        server.answer("POST /v1/pair", .json(201, Data(other.utf8)))
        try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw"))
        answered.signal()
        await asking.value
        #expect(questionsSent == 0)
    }

    private var questionsSent: Int { server.requests.count { $0.line == "POST /v1/ask" } }

    @Test func saysWhenNothingAnswersIt() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("POST /v1/ask", example: "ask-nothing-found")
        await question.ask(on: connection).value
        #expect(question.state == .nothing)
        #expect(question.notice == "You haven't marked a speaker as yourself, so I searched everyone's lines.")
    }

    /// docs/api, `POST /v1/ask`: the server "searches everyone's lines that day and says so in `notice`".
    @Test func passesOnWhatTheServerSaysAboutHowItLooked() async throws {
        let connection = try await pairedConnection(to: server)
        let answer = String(decoding: try example("ask"), as: UTF8.self).replacing(#""notice": null"#, with: #""notice": "I searched everyone's lines.""#)
        server.answer("POST /v1/ask", .json(200, Data(answer.utf8)))
        await question.ask(on: connection).value
        guard case .answered = question.state else { throw ServerError.notFound }
        #expect(question.notice == "I searched everyone's lines.")
    }

    /// The server itself is fine, and Settings must not say otherwise.
    @Test func passesOnWhyTheModelGaveNoAnswerAndAsksAgainWhenTold() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("POST /v1/ask", 424, example: "error-model-away")
        await question.ask(on: connection).value
        #expect(question.state == .failed(.refused(
            status: 424, code: "model_away",
            message: "The language model is off or too busy. Check that it is running, then ask again."
        )))
        #expect(connection.reach == .reachable)
        try server.answer("POST /v1/ask", example: "ask")
        await question.ask(on: connection).value
        guard case .answered = question.state else { throw ServerError.notFound }
    }

    /// A server from before questions, or without a model, says nothing or no.
    @Test(arguments: [(#""can_ask":true,"#, true), (#""can_ask":false,"#, false), ("", false)])
    func offersToAskOnlyWhereItCanBeAnswered(said: String, offered: Bool) async throws {
        let connection = try await pairedConnection(to: server)
        server.answer("GET /v1/search", .json(200, Data(#"{"restore_id":"r",\#(said)"query":"zebra","results":[]}"#.utf8)))
        let search = RecordingSearch(typingPause: .zero)
        search.text = "zebra"
        await search.run(on: connection, recordings: { [] })
        #expect(search.canAsk == offered)
    }
}
