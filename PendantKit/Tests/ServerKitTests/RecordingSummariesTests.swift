import Foundation
import Testing
@testable import ServerKit

// The intent is the plan's "Titles, summaries and action items" and "Daily recap", on the iPhone. The
// first answers are examples from docs/api.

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
        #expect(recap.newestFirst.map(\.item.startMs) == [7320, 8280, 9600])
        #expect(recap.newestFirst.allSatisfy { $0.recording.key == key })
        // The owner's ask is the actual time something was said. The example's are 7, 8 and 9 seconds in.
        #expect(try recap.newestFirst.map(\.item.saidAt) == [12, 13, 14].map { try Date("2026-12-24T15:04:\($0)Z", strategy: .iso8601) })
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

    /// The owner's ask: recordings without words are hidden, and one that waits for its transcript never is.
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
        // As the list under it is ordered.
        #expect(recaps[page(5)]?.first?.newestFirst.map(\.item.text) == ["First of 7", "Then of 7", "First of 5", "Then of 5", "First of 3", "Then of 3"])
    }

    /// DESIGN.md: "A day without a recap has nothing in its place."
    @Test func leavesOutADayUntilThereIsSomethingToShow() async throws {
        let connection = try await pairedConnection(to: server)
        try server.answer("GET /v1/recordings", example: "recordings")
        try answerOneRecap { $0["status"] = "queued"; $0["text"] = NSNull(); $0["action_items"] = [Any]() }
        let summaries = summaries()
        async let _ = summaries.follow(connection)
        try await wait { summaries.title(of: key) != nil }
        #expect(summaries.recaps(for: [key]).isEmpty)

        try answerOneRecap { $0["status"] = "queued"; $0["text"] = NSNull() }
        try await wait { summaries.recaps(for: [key])[key]?.first?.newestFirst.count == 3 }
        try answerOneRecap { $0["status"] = "failed"; $0["text"] = NSNull(); $0["action_items"] = [Any]() }
        try await wait { summaries.recaps(for: [key])[key]?.first?.status == .failed }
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
