import AVFoundation
import Foundation
import PendantSimulator
import Testing
@testable import PendantKit
@testable import ServerKit
import TestSupport

// The intent is the roadmap's "Export from the iPhone and the server": one recording or several as
// M4A, with the transcript as text when there is one, also without a server, and nothing left over.

/// 2026-12-24 15:04:05 UTC, the time in the transcript example.
private let start = Date(timeIntervalSince1970: 1_798_124_645)
private let hour: TimeInterval = 3600

@MainActor
final class SharingTests {
    private let server = StandInServer()
    private let folder = Scratch.run.folder()
    private var shared: URL { folder.appending(path: "Shared") }
    private let copies: TemporaryCopies
    private var cache: TranscriptCache { TranscriptCache(folder: folder.appending(path: "Transcripts")) }
    private let store: PageStore

    init() throws {
        store = try PageStore(url: nil)
        copies = TemporaryCopies(folder: folder)
    }
    deinit { try? FileManager.default.removeItem(at: folder) }

    private func connection(paired: Bool) async throws -> ServerConnection {
        try server.answer("POST /v1/pair", 201, example: "pair-response")
        let connection = ServerConnection(
            storage: StandInStorage(), deviceName: "iPhone", appVersion: "0.1", session: server.session
        )
        if paired { try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw")) }
        return connection
    }

    private func sharing(
        _ connection: ServerConnection, timeZone: String = "UTC", locale: String = "en_US",
        hidden: @escaping @MainActor () -> DeletedPages = { .init() }
    ) throws -> RecordingSharing {
        RecordingSharing(
            connection: connection, cache: cache, hidden: hidden, copies: copies, timeZone: try #require(TimeZone(identifier: timeZone)),
            locale: Locale(identifier: locale)
        )
    }

    /// Saves the pendant's speech from page 100, as in the transcript example. Gives every saved recording, oldest first.
    private func record(_ pages: [SimulatedPendant.Page]? = nil) async throws -> [Recording] {
        let pages = pages ?? SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start)
        try await store.save(
            pages.map { StoredPage(session: 1, run: 1, index: $0.index, body: $0.body) },
            from: PageStore.Source(deviceID: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123)
        )
        return try await store.recordings().sorted { $0.pages.lowerBound < $1.pages.lowerBound }
    }

    private func share(_ recordings: [Recording], with sharing: RecordingSharing) async throws -> SharedFiles {
        try await sharing.files(for: recordings) { [store] in try await store.opusPackets(in: $0) }
    }

    private func names(_ files: SharedFiles) -> [String] { files.urls.map(\.lastPathComponent) }

    private var filesLeft: [String] {
        FileManager.default.enumerator(atPath: shared.path)?.compactMap { $0 as? String } ?? []
    }

    @Test func sharesTheSoundAndTheWords() async throws {
        let connection = try await connection(paired: true)
        try server.answer("GET /v1/transcript", example: "transcript")
        let files = try await share(record(), with: sharing(connection, timeZone: "America/New_York"))

        #expect(names(files) == ["2026-12-24_10-04-05.m4a", "2026-12-24_10-04-05.txt"])
        // 587 packets of 20 ms.
        #expect(try await AVURLAsset(url: files.urls[0]).load(.duration).seconds == 11.74)
        #expect(try String(contentsOf: files.urls[1], encoding: .utf8) == """
            2026-12-24 10:04\u{202F}AM, America/New_York
            Length 0:00:12

            [10:04\u{202F}AM] Speaker 1: Hello from the simulated pendant, this is a made up recording, used to test the app
            [10:04\u{202F}AM] Speaker 1: when no real device is connected, remember to buy coffee, call the dentist, and send
            [10:04\u{202F}AM] Speaker 1: the project notes on Friday.

            """)
        #expect((files.encrypted, files.withoutWords) == (0, 0))

        files.remove()
        #expect(filesLeft == [])
    }

    /// The owner's ask: each line says when it was said, on the clock of the place and the way the iPhone
    /// writes times. The lines start 0, 4.68 and 9.8 seconds into the recording.
    @Test(arguments: [
        // Two seconds before midnight, before the clocks go back and before they go forward.
        (1_798_174_798, "en_US", ["11:59\u{202F}PM", "12:00\u{202F}AM", "12:00\u{202F}AM"]),
        (1_793_512_798, "en_US", ["1:59\u{202F}AM", "1:00\u{202F}AM", "1:00\u{202F}AM"]),
        (1_805_007_598, "en_US", ["1:59\u{202F}AM", "3:00\u{202F}AM", "3:00\u{202F}AM"]),
        (1_798_174_798, "en_US@hours=h23", ["23:59", "00:00", "00:00"]),
        // Time since the pendant started, not a date.
        (60, "en_US", ["0:00:00", "0:00:04", "0:00:09"]),
    ])
    func saysWhenEachLineWasSaid(second: Int, locale: String, times: [String]) async throws {
        let connection = try await connection(paired: true)
        try server.answer("GET /v1/transcript", example: "transcript")
        let recordings = try await record(SimulatedPendant.audioPages(
            SimulatedPendant.speech, firstIndex: 100, startingAt: Date(timeIntervalSince1970: TimeInterval(second))
        ))
        let files = try await share(recordings, with: sharing(connection, timeZone: "America/New_York", locale: locale))
        let text = try String(contentsOf: files.urls[1], encoding: .utf8)
        #expect(text.matches(of: /\[(.+?)\]/).map { String($0.1) } == times)
    }

    /// The server's export, docs/export.md: the text says who spoke. Each line carries the name given to
    /// the speaker, else their number, and nothing when the server couldn't tell or says nothing about
    /// speakers, as an older one.
    @Test func saysWhoSaidEachLine() async throws {
        let connection = try await connection(paired: true)
        let speech = SimulatedPendant.speech
        let recordings = try await record(
            SimulatedPendant.audioPages(speech + speech + speech, firstIndex: 100, startingAt: start)
        )
        // The conversation between Anna and somebody unnamed, with its third line given to nobody.
        var answer = try #require(JSONSerialization.jsonObject(with: example("transcript-speakers")) as? [String: Any])
        var transcript = try #require(answer["transcript"] as? [String: Any])
        var segments = try #require(transcript["segments"] as? [[String: Any]])
        segments[2]["speaker"] = NSNull()
        transcript["segments"] = segments
        answer["transcript"] = transcript
        server.answer("GET /v1/transcript", .json(200, try JSONSerialization.data(withJSONObject: answer)))
        #expect(try await lines(of: recordings, with: sharing(connection)).prefix(4) == [
            "Speaker 1: Good morning. Did you sleep well after the long drive back from the lake?",
            "Anna: I did thank you. The new bed is much better than the old one we had.",
            "That is good to hear. I am making coffee now and there is bread on the table.",
            "Anna: Coffee sounds great. I have to call the plumber today because the kitchen sink is leaking again.",
        ])

        transcript["speakers"] = nil
        transcript["segments"] = segments.map { $0.filter { $0.key != "speaker" } }
        answer["transcript"] = transcript
        server.answer("GET /v1/transcript", .json(200, try JSONSerialization.data(withJSONObject: answer)))
        #expect(try await lines(of: recordings, with: sharing(connection)).first
            == "Good morning. Did you sleep well after the long drive back from the lake?")
    }

    /// What was said, line by line, without the times.
    private func lines(of recordings: [Recording], with sharing: RecordingSharing) async throws -> [String] {
        let files = try await share(recordings, with: sharing)
        defer { files.remove() }
        let text = try String(contentsOf: files.urls[1], encoding: .utf8)
        return text.split(separator: "\n").compactMap { $0.wholeMatch(of: /\[.+?\] (.*)/).map { String($0.1) } }
    }

    @Test func aRecordingDeletedWhileItsFilesAreMadeIsNotShared() async throws {
        let recordings = try await record()
        var hidden = DeletedPages()
        let sharing = try sharing(await connection(paired: false), hidden: { hidden })
        await #expect(throws: RecordingSharing.Deleted.self) {
            _ = try await sharing.files(for: recordings) { [store] in
                hidden = DeletedPages([Deletion(source: $0.source, pages: $0.pages, askedAt: .now)])
                return try await store.opusPackets(in: $0)
            }
        }
        #expect(filesLeft == [])

        hidden = DeletedPages()
        let files = try await share(recordings, with: sharing)
        #expect(files.canBeShared(without: hidden))
        #expect(!files.canBeShared(without: DeletedPages([Deletion(source: recordings[0].source, pages: 104...104, askedAt: .now)])))
        // Whoever still has them after they were taken back can't offer them.
        files.remove()
        #expect(!files.canBeShared(without: hidden))
    }

    /// The transcript is of pages 100 to 108, and this iPhone has the recording up to 106. Somebody deletes the
    /// last two while the next recording is made ready, or once everything is.
    @Test(arguments: [false, true]) func wordsOfPagesThisIPhoneLacksAreTakenBackWithThem(isPrepared: Bool) async throws {
        let connection = try await connection(paired: true)
        try server.answer("GET /v1/transcript", example: "transcript")
        let speech = SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start).prefix(7)
        let recordings = try await record(
            speech + SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 200, startingAt: start + hour)
        )
        #expect(recordings.map(\.pages) == [100...106, 200...208])
        let deleted = DeletedPages([Deletion(source: recordings[0].source, pages: 107...108, askedAt: .now)])
        var hidden = DeletedPages()
        let sharing = try sharing(connection, hidden: { hidden })
        if isPrepared {
            let files = try await share(recordings, with: sharing)
            #expect(names(files).contains("2026-12-24_15-04-05.txt"))
            #expect(files.canBeShared(without: hidden))
            #expect(!files.canBeShared(without: deleted))
        } else {
            await #expect(throws: RecordingSharing.Deleted.self) {
                _ = try await sharing.files(for: recordings) { [store] in
                    if $0 == recordings[1] { hidden = deleted }
                    return try await store.opusPackets(in: $0)
                }
            }
            #expect(filesLeft == [])
        }
    }

    /// The transcript is of pages 100 to 108. Somebody deleted the last two, and what is left has the same first page.
    @Test func wordsOfADeletedPartAreNotShared() async throws {
        try await sharesNoWordsOfADeletedPart(isCached: false)
    }

    @Test(.needsUnlockedScreen) func savedWordsOfADeletedPartAreNotShared() async throws {
        try await sharesNoWordsOfADeletedPart(isCached: true)
    }

    private func sharesNoWordsOfADeletedPart(isCached: Bool) async throws {
        let connection = try await connection(paired: true)
        let recording = try #require(try await record().first)
        let answer = try JSONDecoder.server.decode(TranscriptAnswer.self, from: example("transcript"))
        if isCached {
            let serverID = try #require(connection.serverID)
            try await cache.save(.init(serverID: serverID, lastPage: 108, transcript: answer.transcript), for: RecordingKey(
                pendantId: recording.source.deviceID, storageInstance: recording.source.storageInstance, firstPage: 100
            ))
        } else {
            try server.answer("GET /v1/transcript", example: "transcript")
        }
        try await store.delete([recording])
        let before = Array(SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start).prefix(7))
        #expect(before.map(\.index) == Array(100...106))
        let rest = try PageStore(url: nil)
        try await rest.save(before.map { StoredPage(session: 1, run: 1, index: $0.index, body: $0.body) }, from: recording.source)
        let left = try await rest.recordings()
        let hidden = DeletedPages([Deletion(source: recording.source, pages: 107...108, askedAt: .now)])

        let files = try await sharing(connection, hidden: { hidden }).files(for: left) { try await rest.opusPackets(in: $0) }
        #expect(names(files) == ["2026-12-24_15-04-05.m4a"])
        #expect(files.withoutWords == 1)
    }

    @Test func sharesTheSoundWithoutAServer() async throws {
        let files = try await share(record(), with: sharing(connection(paired: false)))
        #expect(names(files) == ["2026-12-24_15-04-05.m4a"])
        // Nobody who has no server is told that words are missing.
        #expect(files.withoutWords == 0)
        #expect(server.requests.isEmpty)
    }

    @Test(.needsUnlockedScreen) func usesTheWordsItHasWhenTheServerIsAwayAndAsksItOnce() async throws {
        let connection = try await connection(paired: true)
        let recordings = try await record(
            SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start)
                + SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 200, startingAt: start + hour)
                + SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 300, startingAt: start + 2 * hour)
        )
        try server.answer("GET /v1/transcript", example: "transcript")
        try await share([recordings[0]], with: sharing(connection)).remove()
        let answer = try JSONDecoder.server.decode(TranscriptAnswer.self, from: example("transcript"))
        try await cache.save(
            .init(serverID: #require(connection.serverID), lastPage: 208, transcript: answer.transcript),
            for: RecordingKey(pendantId: 0xF000_0000_0000_0B52, storageInstance: 1_733_774_400_123, firstPage: 200)
        )

        server.answer("GET /v1/transcript", .failure(.cannotConnectToHost))
        let asked = server.requests.count
        let files = try await share(recordings, with: sharing(connection))
        #expect(names(files) == [
            "2026-12-24_15-04-05.m4a", "2026-12-24_16-04-05.m4a", "2026-12-24_16-04-05.txt", "2026-12-24_17-04-05.m4a",
        ])
        #expect((files.withoutWords, files.serverProblem) == (2, .notReachable))
        #expect(server.requests.count == asked + 1)
    }

    @Test func saysWhatIsLeftOut() async throws {
        let connection = try await connection(paired: true)
        let speech = SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start)
        let recordings = try await record(speech + [SimulatedPendant.encryptedPage(109, at: start + 11.74)])
        try server.answer("GET /v1/transcript", example: "transcript-queued")
        let waiting = try await share(recordings, with: sharing(connection))
        #expect((waiting.encrypted, waiting.withoutWords, waiting.serverProblem) == (1, 1, nil))

        try server.answer("GET /v1/transcript", example: "transcript")
        let files = try await share(recordings, with: sharing(connection))
        #expect((files.encrypted, files.withoutWords) == (1, 0))
        let text = try String(contentsOf: files.urls[1], encoding: .utf8)
        #expect(text.contains("Length 0:00:12\nPart of this recording is encrypted and left out.\n\n[3:04\u{202F}PM] Speaker 1: Hello"))
        // The example was made from pages 100 to 108.
        #expect(text.hasSuffix("on Friday.\n\nThe rest of this recording is not transcribed yet.\n"))
    }

    /// The pendant can start two recordings in one second when its clock is set back.
    @Test func givesEachRecordingANameOfItsOwn() async throws {
        let recordings = try await record(
            SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 100, startingAt: start)
                + SimulatedPendant.audioPages(Array(SimulatedPendant.speech.prefix(100)), firstIndex: 200, startingAt: start + hour)
                + SimulatedPendant.audioPages(Array(SimulatedPendant.speech.prefix(50)), firstIndex: 300, startingAt: start)
        )
        let files = try await share(recordings, with: sharing(connection(paired: false)))
        #expect(names(files) == ["2026-12-24_15-04-05.m4a", "2026-12-24_16-04-05.m4a", "2026-12-24_15-04-05-2.m4a"])
        #expect(try await AVURLAsset(url: files.urls[2]).load(.duration).seconds == 1)
    }

    @Test func leavesNothingWhenItIsCancelledOrFails() async throws {
        let sharing = try sharing(await connection(paired: false))
        let recordings = try await record()
        let packets = try await store.opusPackets(in: recordings[0])
        var left: [String] = []
        let cancelled = Task {
            try await sharing.files(for: [recordings[0], recordings[0]]) { _ in
                if sharing.progress == .init(done: 1, total: 2) {
                    left = filesLeft
                    withUnsafeCurrentTask { $0?.cancel() }
                }
                return packets
            }
        }
        await #expect(throws: CancellationError.self) { try await cancelled.value }
        #expect(left.contains { $0.hasSuffix("2026-12-24_15-04-05.m4a") })
        #expect(filesLeft == [])
        #expect(sharing.progress == nil)

        await #expect(throws: CocoaError.self) {
            try await sharing.files(for: recordings) { _ in throw CocoaError(.fileReadUnknown) }
        }
        #expect(filesLeft == [])
    }

    @Test func removesWhatACrashLeft() async throws {
        _ = try await share(record(), with: sharing(connection(paired: false)))
        #expect(filesLeft.contains { $0.hasSuffix(".m4a") })
        copies.removeAll()
        #expect(filesLeft == [])
    }
}
