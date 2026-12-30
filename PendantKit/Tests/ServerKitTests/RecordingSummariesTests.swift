import Foundation
import PendantKit
import Testing
@testable import ServerKit
import TestSupport

// The intent is the plan's "Titles, summaries and action items" and "Daily recap", on the iPhone, and what
// DESIGN.md says a row and a day show. The first answers are examples from docs/api.

private let key = RecordingKey(pendantId: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123, firstPage: 100)
private let title = "Test recording and three reminders"

@MainActor
final class RecordingSummariesTests {
    private let server = StandInServer()
    private let folder = Scratch.run.folder()

    deinit { try? FileManager.default.removeItem(at: folder) }

    private func summaries() -> RecordingSummaries {
        RecordingSummaries(cache: TranscriptCache(folder: folder), pause: .milliseconds(10))
    }

    @Test(.needsUnlockedScreen) func readsTitlesAndRecapsAlsoWhileTheServerIsAway() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/recordings", example: "recordings")
        try server.answer("GET /v1/recaps", example: "recaps")
        let summaries = summaries()
        let following = Task { await summaries.follow(connection) }
        try await wait { summaries.title(of: key) != nil }
        // Asking again means the first answers have been saved.
        try await wait { server.requests.filter { $0.line == "GET /v1/recaps" }.count > 1 }
        following.cancel()
        await following.value

        for line in ["GET /v1/recordings", "GET /v1/recaps"] { server.answer(line, .failure(.cannotConnectToHost)) }
        let later = self.summaries()
        async let _ = later.follow(connection)
        try await wait { connection.reach == .failed(.notReachable) }
        #expect(later.title(of: key) == title)
        let recap = try #require(later.recaps(for: [key])[key]?.first)
        #expect(recap.text?.hasPrefix("You made one short test recording") == true)
        #expect(recap.newestFirst.map(\.item.startMs) == [9600, 8280, 7320])
        #expect(recap.newestFirst.allSatisfy { $0.recording.key == key })
        // The owner's ask is the actual time something was said. The example's are 7, 8 and 9 seconds in.
        #expect(try recap.newestFirst.map(\.item.saidAt) == [14, 13, 12].map { try Date("2026-12-24T15:04:\($0)Z", strategy: .iso8601) })
    }

    /// Over years there are thousands of recordings, and only the newest are asked for while the app is open.
    @Test func picksUpWhatIsWrittenLaterAndKeepsWhatIsOlder() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecordings { $0.query == "limit=100" ? ([10: nil, 9: nil], "p2") : $0.query?.contains("before=p2") == true ? ([1: "Oldest"], nil) : nil }
        try answerRecaps { $0.query == nil ? (["24": [9], "23": [8]], "2026-12-23") : $0.query == "before=2026-12-23" ? (["01": [1]], nil) : nil }
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { summaries.title(of: page(1)) == "Oldest" }
        #expect(summaries.title(of: page(10)) == nil)
        #expect(summaries.recaps(for: [page(1), page(8)]).count == 2)

        // The 24th is gone: its only recording was removed from the server.
        try answerRecordings { $0.query == nil ? ([10: "Newest", 9: nil], "p2") : nil }
        try answerRecaps { $0.query == "limit=7" ? (["25": [10], "23": [8]], "2026-12-23") : nil }
        try await wait { summaries.title(of: page(10)) == "Newest" }
        #expect(summaries.title(of: page(1)) == "Oldest")
        let recaps = summaries.recaps(for: [1, 8, 9, 10].map(page))
        #expect(recaps.mapValues { $0.map(\.day) } == [page(10): ["2026-12-25"], page(8): ["2026-12-23"], page(1): ["2026-12-01"]])
    }

    /// The bug: what the server answered before a title was corrected put the old one back, and for a recording that is
    /// not among the newest nothing asked again.
    @Test(arguments: [true, false]) func keepsACorrectedTitleWhenAnOlderAnswerComesLate(isFirst: Bool) async throws {
        let connection = try await pairedConnection(to: server)
        let arrives = DispatchSemaphore(value: 0)
        let old: [Int: String?] = [10: "Newest", 1: "Onna"]
        try answerRecaps { _ in ([:], nil) }
        try answerRecordings { $0.query == "limit=100" ? (old, nil) : ([10: "Newest"], "p2") }
        let summaries = summaries()
        func timesAsked(_ line: String) -> Int { server.requests.count { $0.line == line } }
        if isFirst { server.answer("GET /v1/recordings", .held(arrives, 200, try Self.recordings(old, before: nil))) }
        async let _ = summaries.follow(connection)
        if isFirst {
            try await wait { timesAsked("GET /v1/recordings") == 1 }
        } else {
            try await wait { summaries.title(of: page(1)) == "Onna" }
            let recaps = Self.data(["restore_id": "r", "time_zone": "UTC", "recaps": [Any](), "next_before": NSNull()])
            server.answer("GET /v1/recaps", .held(arrives, 200, recaps))
            let asked = timesAsked("GET /v1/recaps")
            try await wait { timesAsked("GET /v1/recaps") > asked }
        }
        await summaries.corrected(page(1), title: "Anna", lastPage: 1)
        // Nothing newer comes after the old answer, or it would put the title right again before anybody looks.
        server.answer("GET /v1/recordings", .nothing)
        let asked = timesAsked("GET /v1/recordings")
        arrives.signal()
        try await wait { timesAsked("GET /v1/recordings") > asked }
        #expect(summaries.title(of: page(1)) == "Anna")
    }

    /// The list hides recordings without words, and never one that waits for its transcript.
    @Test func knowsInWhichRecordingsNobodySpoke() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecaps { _ in ([:], nil) }
        func answer(_ hasWords: [Int: Any]) throws {
            let recordings = try hasWords.map { page, hasWords in
                try Self.recording(page, title: nil).merging(["last_page": page + 4, "has_words": hasWords]) { $1 }
            }
            server.answer("GET /v1/recordings", .json(200, Self.data(["restore_id": "r", "recordings": recordings, "next_before": NSNull()])))
        }
        try answer([10: false, 20: true, 30: NSNull()])
        let summaries = summaries()
        let following = Task { await summaries.follow(connection) }
        try await wait { summaries.isWordless(page(10), lastPage: 14) }
        #expect(!summaries.isWordless(page(20), lastPage: 24))
        #expect(!summaries.isWordless(page(30), lastPage: 34))
        // More of it was synced since, and nobody has listened to that yet.
        #expect(!summaries.isWordless(page(10), lastPage: 15))

        // The server has the rest now, and works on it.
        try answer([10: NSNull(), 20: true, 30: false])
        try await wait { summaries.isWordless(page(30), lastPage: 34) }
        #expect(!summaries.isWordless(page(10), lastPage: 14))

        // The list looks the same while the server is away.
        let asked = server.requests.count
        try await wait { server.requests.count > asked + 2 }
        following.cancel()
        await following.value
        server.answer("GET /v1/recordings", .failure(.cannotConnectToHost))
        let later = self.summaries()
        async let _ = later.follow(connection)
        try await wait { later.isWordless(page(30), lastPage: 34) }
    }

    /// An overview that an earlier version saved has titles, which are shown until the server answers.
    @Test func readsWhatWasSavedBeforeItKnewOfWords() throws {
        let saved = Data(#"{"titles": [], "recaps": []}"#.utf8)
        #expect(try JSONDecoder().decode(RecordingSummaries.Overview.self, from: saved) == .init())
    }

    @Test func putsARecapAtItsNewestRecordingOnThisIPhone() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecordings { _ in ([:], nil) }
        // Yesterday's is in no recording this iPhone has.
        try answerRecaps { _ in (["24": [3, 5, 7], "23": [2]], nil) }
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { !summaries.recaps(for: [page(5)]).isEmpty }
        let recaps = summaries.recaps(for: [page(3), page(5)])
        #expect(Set(recaps.keys) == [page(5)])
        // DESIGN.md on to-dos: "The newest comes first, as with the rows."
        #expect(recaps[page(5)]?.first?.newestFirst.map(\.item.text) == ["Then of 7", "First of 7", "Then of 5", "First of 5", "Then of 3", "First of 3"])
    }

    /// DESIGN.md: a day whose recap is being written says "Recap not ready".
    @Test func knowsOfARecapThatIsBeingWritten() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/recordings", example: "recordings")
        try answerOneRecap { $0["status"] = "queued"; $0["text"] = NSNull(); $0["action_items"] = [Any]() }
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { summaries.recaps(for: [key])[key] != nil }
        let recap = try #require(summaries.recaps(for: [key])[key]?.first)
        #expect((recap.status, recap.sentences, recap.newestFirst.count) == (.queued, [], 0))
    }

    /// DESIGN.md: "one sentence to a line", in the server's own words.
    @Test(arguments: [
        (
            "Mr. Okafor will split the repair with you. The samples go to Dana at 9 a.m. on Monday.",
            ["Mr. Okafor will split the repair with you.", "The samples go to Dana at 9 a.m. on Monday."]
        ),
        ("  You called the dentist.\nYou bought coffee.  ", ["You called the dentist.", "You bought coffee."]),
        // Half a sentence says something else, so what doesn't come apart cleanly stays in one piece.
        ("Today:\n- coffee\n- the dentist", ["Today:\n- coffee\n- the dentist"]),
        ("\"Is it $3,200?\" Marco asked. You said yes.", ["\"Is it $3,200?\" Marco asked. You said yes."]),
        ("", []),
    ])
    func aRecapComesApartAtItsSentences(text: String, sentences: [String]) throws {
        var answer = try JSONSerialization.jsonObject(with: example("recaps")) as! [String: Any]
        var recap = (answer["recaps"] as! [[String: Any]])[0]
        recap["text"] = text
        answer["recaps"] = [recap]
        #expect(try JSONDecoder.server.decode(RecapsAnswer.self, from: Self.data(answer)).recaps[0].sentences == sentences)
    }

    /// The names in a row are the owner's choice for this list. A server from before it named them says nothing.
    @Test(.needsUnlockedScreen) func knowsWhoSpokeAlsoWhileTheServerIsAway() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecaps { _ in ([:], nil) }
        try answerPeople([10: ["Dana", "Luis"], 9: [], 8: nil])
        let summaries = summaries()
        let following = Task { await summaries.follow(connection) }
        try await wait { summaries.people(in: page(10)) == ["Dana", "Luis"] }
        #expect(summaries.people(in: page(9)) == [])
        #expect(summaries.people(in: page(8)) == [])
        // Asking again means the first answers have been saved.
        let asked = server.requests.count
        try await wait { server.requests.count > asked + 2 }
        following.cancel()
        await following.value

        server.answer("GET /v1/recordings", .failure(.cannotConnectToHost))
        let later = self.summaries()
        async let _ = later.follow(connection)
        try await wait { later.people(in: page(10)) == ["Dana", "Luis"] }
        let deleted = DeletedPages([Deletion(
            source: .init(deviceID: key.pendantId, storageInstance: key.storageInstance), pages: 10...10, askedAt: .now
        )])
        #expect(later.people(in: page(10), without: deleted) == [])
    }

    /// Naming a voice in one recording names it in others, also in those that are too old to be asked about each time.
    @Test func asksAboutEveryRecordingAgainOnceSomebodyIsNamed() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecaps { _ in ([:], nil) }
        try answerPeople([10: []], [1: []])
        // Longer than the test may take, so only the change can make it ask again.
        let summaries = RecordingSummaries(cache: TranscriptCache(folder: folder), pause: .seconds(600))
        let following = Task { await summaries.follow(connection) }
        defer { following.cancel() }
        try await wait { summaries.title(of: page(1)) != nil }

        try answerPeople([10: ["Dana"]], [1: ["Dana"]])
        await summaries.peopleChanged()
        try await wait { summaries.people(in: page(1)) == ["Dana"] }
        #expect(summaries.people(in: page(10)) == ["Dana"])
    }

    /// A name that the owner changed or took back isn't shown again. The server can be gone right after it did that,
    /// and then nothing but this iPhone knows.
    @Test(.needsUnlockedScreen) func aNameThatWasTakenBackLeavesTheListWithoutAnotherAnswer() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecaps { _ in ([:], nil) }
        try answerPeople([100: ["Anna", "Ben"], 90: ["Ben", "Luis"]], [1: ["Anna"]])
        let cache = TranscriptCache(folder: folder)
        let summaries = RecordingSummaries(cache: cache, pause: .seconds(600))
        let following = Task { await summaries.follow(connection) }
        defer { following.cancel() }
        try await wait { summaries.people(in: page(1)) == ["Anna"] }
        server.answer("GET /v1/recordings", .failure(.cannotConnectToHost))
        try server.answer("GET /v1/transcript", example: "transcript-speakers")
        let transcript = RecordingTranscript(of: key, lastPage: 118, connection: connection, cache: cache, summaries: summaries, hidden: { .init() })
        await transcript.follow()
        func names(_ summaries: RecordingSummaries) -> [[String]] { [100, 90, 1].map { summaries.people(in: page($0)) } }

        let anna = Person(id: "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677", name: "Anna"), renamed = Person(id: anna.id, name: "Anna Maria")
        server.answer("PATCH /v1/people/\(anna.id)", .json(200, Data(try String(decoding: example("person"), as: UTF8.self)
            .replacing("Anna", with: renamed.name).utf8)))
        try await transcript.rename(anna, renamed.name)
        #expect(names(summaries) == [["Anna Maria", "Ben"], ["Ben", "Luis"], ["Anna Maria"]])

        // In this one recording it was somebody else.
        let another = try String(decoding: example("transcript-speakers"), as: UTF8.self)
            .replacing(anna.id, with: "019b56b4-0000-7000-8000-000000000000").replacing("\"Anna\"", with: "\"Dana\"")
        server.answer("PUT /v1/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a5/speakers/2", .json(200, Data(another.utf8)))
        try await transcript.name(.init(number: 2, person: renamed), "Dana")
        #expect(names(summaries) == [["Ben"], ["Ben", "Luis"], ["Anna Maria"]])

        // The owner's own name is never in a row.
        server.answer("PUT /v1/people/self", .json(204, Data()))
        try await NamedPeople(connection: connection, summaries: summaries).markSelf(Person(id: "ben", name: "Ben"))
        #expect(names(summaries) == [[], ["Luis"], ["Anna Maria"]])

        server.answer("DELETE /v1/people/\(anna.id)", .json(204, Data()))
        try await transcript.remove(renamed)
        #expect(names(summaries) == [[], ["Luis"], []])
        following.cancel()
        await following.value

        let later = self.summaries()
        async let _ = later.follow(connection)
        try await wait { later.people(in: page(90)) == ["Luis"] }
        #expect(names(later) == [[], ["Luis"], []])
    }

    /// DESIGN.md: a row says how many to-dos were said in it. The recap of a server in another time zone can be about
    /// the recordings of two of this iPhone's days, and stands with the later one.
    @Test func countsTheToDosOfEachRecordingOfARecap() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecordings { _ in ([10: "Late", 9: "Early", 8: "The day before"], nil) }
        try answerRecaps { _ in (["24": [9, 10], "23": [8]], nil) }
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { !summaries.recaps(for: [page(10)]).isEmpty }
        #expect(summaries.toDoCounts() == [page(10): 2, page(9): 2, page(8): 2])
        let deleted = DeletedPages([Deletion(
            source: .init(deviceID: key.pendantId, storageInstance: key.storageInstance), pages: 8...8, askedAt: .now
        )])
        #expect(summaries.toDoCounts(without: deleted) == [page(10): 2, page(9): 2])
    }

    /// DESIGN.md: a row says "Transcript not ready" or "Could not transcribe" where its title would be.
    @Test func knowsWhyARecordingHasNoWords() async throws {
        let connection = try await pairedConnection(to: server)
        try answerRecaps { _ in ([:], nil) }
        let recordings = try [10: "ready", 9: "queued", 8: "failed"].map { (page: Int, status: String) in
            try Self.recording(page, title: status).merging(["transcript_status": status]) { $1 }
        }
        server.answer("GET /v1/recordings", .json(200, Self.data(["restore_id": "r", "recordings": recordings, "next_before": NSNull()])))
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { summaries.title(of: page(10)) != nil }
        #expect([10, 9, 8, 7].map { summaries.missingTranscript(of: page($0)) } == [nil, .queued, .failed, nil])
    }

    /// One server's words must not be shown as another's.
    @Test func forgetsWhatTheServerItLeftHadWritten() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/recordings", example: "recordings")
        try server.answer("GET /v1/recaps", example: "recaps")
        let summaries = summaries()
        let following = Task { await summaries.follow(connection) }
        try await wait { summaries.title(of: key) == title }
        following.cancel()
        await following.value

        try connection.disconnect()
        await summaries.follow(connection)
        #expect(summaries.title(of: key) == nil)
        #expect(summaries.recaps(for: [key]).isEmpty)
    }

    // MARK: - Answers in the shapes of docs/api, with one page for each recording

    private func page(_ first: Int) -> RecordingKey {
        RecordingKey(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: first)
    }

    nonisolated private static func recording(_ page: Int, title: String?) throws -> [String: Any] {
        let answer = try JSONSerialization.jsonObject(with: example("recordings")) as! [String: Any]
        var recording = (answer["recordings"] as! [[String: Any]])[0]
        recording["id"] = "\(page)"
        recording["first_page"] = page
        recording["title"] = title ?? NSNull()
        return recording
    }

    /// - Parameter answer: the titles by first page, and where older ones start. Nil closes the connection.
    private func answerRecordings(_ answer: @escaping @Sendable (StandInServer.Request) -> ([Int: String?], String?)?) throws {
        server.answer("GET /v1/recordings", .reply { request in
            guard let (titles, next) = answer(request) else { return .failure(.cannotConnectToHost) }
            return .json(200, try! Self.recordings(titles, before: next))
        })
    }

    nonisolated private static func recordings(_ titles: [Int: String?], before next: String?) throws -> Data {
        let recordings = try titles.sorted { $0.key > $1.key }.map { try recording($0.key, title: $0.value) }
        return data(["restore_id": "r", "recordings": recordings, "next_before": next ?? NSNull()])
    }

    /// - Parameters:
    ///   - people: who spoke in the newest recordings, by first page. Nil where the server doesn't say.
    ///   - older: the same on the second page of the list.
    private func answerPeople(_ people: [Int: [String]?], _ older: [Int: [String]?] = [:]) throws {
        func answer(_ people: [Int: [String]?], before next: String?) throws -> Data {
            let recordings = try people.sorted { $0.key > $1.key }.map { page, names in
                var recording = try Self.recording(page, title: "A title")
                recording["last_page"] = page
                recording["people"] = names
                return recording
            }
            return Self.data(["restore_id": "r", "recordings": recordings, "next_before": next ?? NSNull()])
        }
        let (first, second) = (try answer(people, before: older.isEmpty ? nil : "p2"), try answer(older, before: nil))
        server.answer("GET /v1/recordings", .reply { .json(200, $0.query?.contains("before=p2") == true ? second : first) })
    }

    /// - Parameter answer: the first pages of each day's recordings, by the day in December.
    private func answerRecaps(_ answer: @escaping @Sendable (StandInServer.Request) -> ([String: [Int]], String?)?) throws {
        server.answer("GET /v1/recaps", .reply { request in
            guard let (days, next) = answer(request) else { return .failure(.cannotConnectToHost) }
            let recaps = days.sorted { $0.key > $1.key }.map { day, pages -> [String: Any] in
                [
                    "day": "2026-12-\(day)", "status": "ready", "text": "The \(day)th", "error": NSNull(),
                    "recordings": pages.map { try! Self.recording($0, title: "A title") },
                    "action_items": pages.flatMap { page in
                        [("First", 1000), ("Then", 2000)].map { word, start in
                            ["recording_id": "\(page)", "text": "\(word) of \(page)", "start_ms": start, "end_ms": start + 500] as [String: Any]
                        }
                    },
                ]
            }
            return .json(200, Self.data(["restore_id": "r", "time_zone": "UTC", "recaps": recaps, "next_before": next ?? NSNull()]))
        })
    }

    /// - Parameter change: what is unlike the example.
    private func answerOneRecap(_ change: (inout [String: Any]) -> Void) throws {
        var answer = try JSONSerialization.jsonObject(with: example("recaps")) as! [String: Any]
        var recap = (answer["recaps"] as! [[String: Any]])[0]
        change(&recap)
        answer["recaps"] = [recap]
        server.answer("GET /v1/recaps", .json(200, Self.data(answer)))
    }

    nonisolated private static func data(_ answer: [String: Any]) -> Data { try! JSONSerialization.data(withJSONObject: answer) }
}
