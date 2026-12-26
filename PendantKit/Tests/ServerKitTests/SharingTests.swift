import AVFoundation
import Foundation
import PendantSimulator
import Testing
@testable import PendantKit
@testable import ServerKit

// The intent is the roadmap's "Export from the iPhone and the server": one recording or several as
// M4A, with the transcript as text when there is one, also without a server, and nothing left over.

/// 2026-12-24 15:04:05 UTC, the time in the transcript example.
private let start = Date(timeIntervalSince1970: 1_798_124_645)
private let hour: TimeInterval = 3600

@MainActor
final class SharingTests {
    private let server = StandInServer()
    private let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
    private var shared: URL { folder.appending(path: "Shared") }
    private var cache: TranscriptCache { TranscriptCache(folder: folder.appending(path: "Transcripts")) }
    private let store: PageStore

    init() throws { store = try PageStore(url: nil) }
    deinit { try? FileManager.default.removeItem(at: folder) }

    private func connection(paired: Bool) async throws -> ServerConnection {
        try server.answer("POST /v1/pair", 201, example: "pair-response")
        let connection = ServerConnection(
            storage: StandInStorage(), deviceName: "iPhone", appVersion: "0.1", session: server.session
        )
        if paired { try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw")) }
        return connection
    }

    private func sharing(_ connection: ServerConnection, timeZone: String = "UTC") throws -> RecordingSharing {
        RecordingSharing(
            connection: connection, cache: cache, folder: shared, timeZone: try #require(TimeZone(identifier: timeZone))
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
            2026-12-24 10:04:05, America/New_York
            Length 0:00:12

            [0:00:00] Hello from the simulated pendant, this is a made up recording, used to test the app
            [0:00:04] when no real device is connected, remember to buy coffee, call the dentist, and send
            [0:00:09] the project notes on Friday.

            """)
        #expect((files.encrypted, files.withoutWords) == (0, 0))

        files.remove()
        #expect(filesLeft == [])
    }

    @Test func sharesTheSoundWithoutAServer() async throws {
        let files = try await share(record(), with: sharing(connection(paired: false)))
        #expect(names(files) == ["2026-12-24_15-04-05.m4a"])
        // Nobody who has no server is told that words are missing.
        #expect(files.withoutWords == 0)
        #expect(server.requests.isEmpty)
    }

    @Test func usesTheWordsItHasWhenTheServerIsAwayAndAsksItOnce() async throws {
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
        #expect(text.contains("Length 0:00:12\nPart of this recording is encrypted and left out.\n\n[0:00:00] Hello"))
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
        SharedFiles.removeAll(in: shared)
        #expect(filesLeft == [])
    }
}
