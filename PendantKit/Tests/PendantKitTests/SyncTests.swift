import AVFoundation
import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

private let start = Date(timeIntervalSince1970: 1_798_000_000)
private let source = PageStore.Source(deviceID: 0x51, storageInstance: 7)

/// 9 audio pages, 5 idle pages, 9 more audio pages an hour later, and page 23, which the
/// pendant is still writing.
private func twoConversations() -> [SimulatedPendant.Page] {
    SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 0, startingAt: start)
        + (9..<14).map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
        + SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 14, startingAt: start.addingTimeInterval(3600))
        + [SimulatedPendant.telemetryPage(23, at: start.addingTimeInterval(4000))]
}

private final class Harness {
    let pendant: SimulatedPendant
    let store: PageStore
    let session: PendantSession
    private let task: Task<Void, Never>
    private var snapshots: AsyncStream<PendantSnapshot>.Iterator
    private var lastOutcome: PendantSnapshot.Sync?
    private(set) var lastProgress: PendantSnapshot.Sync?

    init(_ pages: [SimulatedPendant.Page], faults: SimulatedPendant.Faults = .init(), timeout: Duration = .milliseconds(300)) throws {
        pendant = SimulatedPendant(pages: pages, faults: faults)
        store = try PageStore(url: nil)
        let session = PendantSession(transport: pendant, store: store, replyTimeout: timeout, quietTimeout: timeout)
        self.session = session
        snapshots = session.snapshots.makeAsyncIterator()
        task = Task { await session.run() }
    }

    deinit { task.cancel() }

    /// Runs `action`, then waits for a sync result different from the previous one.
    func outcome(isolation: isolated (any Actor)? = #isolation, _ action: () async -> Void) async -> PendantSnapshot.Sync {
        await action()
        while let snapshot = await snapshots.next(isolation: isolation) {
            switch snapshot.sync {
            case .idle: continue
            case .running: lastProgress = snapshot.sync
            case .finished, .failed:
                guard snapshot.sync != lastOutcome else { continue }
                lastOutcome = snapshot.sync
                return snapshot.sync
            }
        }
        return .idle
    }
}

@Suite(.timeLimit(.minutes(1))) struct SyncTests {
    @Test func copiesEverythingAndBuildsRecordings() async throws {
        let harness = try Harness(twoConversations())
        let result = await harness.outcome { await harness.session.connect() }
        #expect(result == .finished(SyncSummary(newPages: 23, missingPages: 0)))

        let recordings = try await harness.store.recordings()
        try #require(recordings.count == 2)
        #expect(recordings.map(\.pages) == [14...22, 0...8])
        #expect(recordings.map(\.startedAt) == [start.addingTimeInterval(3600), start])
        #expect(abs(recordings[0].duration - 11.74) < 0.001)
        #expect(try await harness.store.opusPackets(in: recordings[0]) == SimulatedPendant.speech)
    }

    /// Field numbers of the only commands that are safe to send: time, transfer mode,
    /// device info, status and the request trailer.
    @Test func neverSendsACommandThatChangesStoredData() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        try await Task.sleep(for: .milliseconds(100))
        let commands = try harness.pendant.receivedCommands.map { try ProtobufMessage($0) }
        #expect(Set(commands.flatMap { $0.fields.map(\.number) }) == [6, 8, 14, 21, 30])
        // The last command returns the pendant to normal recording.
        #expect(try commands.last?.message(8)?.varint(1) == 0)
    }

    @Test func secondSyncFetchesOnlyNewPages() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        harness.pendant.setPages(twoConversations() + [SimulatedPendant.telemetryPage(24, at: start.addingTimeInterval(7200))])
        await harness.session.sync()
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...23))
    }

    @Test func reportsDamagedPageAndRecoversItNextTime() async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [3]
        let harness = try Harness(twoConversations(), faults: faults)
        let first = await harness.outcome { await harness.session.connect() }
        #expect(first == .finished(SyncSummary(newPages: 22, missingPages: 1)))

        harness.pendant.setFaults(.init())
        await harness.session.sync()
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    @Test func keepsWhatArrivedBeforeADisconnect() async throws {
        var faults = SimulatedPendant.Faults()
        faults.disconnectBeforePage = 10
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected a failed sync")
            return
        }
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...9))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 13, missingPages: 0)))
    }

    @Test func reportsWhatIsMissingWhenPagesStopArriving() async throws {
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 5
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 5, missingPages: 18)))
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...4))
    }

    @Test func failsWhenNoPagesArriveAtAll() async throws {
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 0
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected a failed sync")
            return
        }
    }

    @Test func unfinishedPageIsFetchedOnceItIsFinished() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    @Test func progressMovesWhileThePendantResendsSavedPages() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        harness.pendant.setPages(twoConversations() + [SimulatedPendant.telemetryPage(24, at: start.addingTimeInterval(7200))])
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 12
        harness.pendant.setFaults(faults)
        await harness.session.sync()
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 0, missingPages: 1)))
        #expect(harness.lastProgress == .running(done: 12, total: 24))
    }

    @Test func wipedPendantIsCopiedFromScratch() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        await harness.session.disconnect()
        harness.pendant.wipe(leaving: SimulatedPendant.audioPages(
            SimulatedPendant.speech, firstIndex: 0, startingAt: start.addingTimeInterval(86_400)
        ))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 8, missingPages: 0)))
        #expect(try await harness.store.recordings().count == 3)
    }

    @Test func emptyPendantFinishesImmediately() async throws {
        let harness = try Harness([])
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
    }
}

struct StorageTests {
    private func stored(_ page: SimulatedPendant.Page) -> StoredPage {
        StoredPage(session: 1, run: 1, index: page.index, body: page.body)
    }

    @Test func playsOnlyTheFullestCopyOfAPage() async throws {
        let store = try PageStore(url: nil)
        let full = SimulatedPendant.audioPages(Array(SimulatedPendant.speech.prefix(72)), firstIndex: 4, startingAt: start)
        let partial = SimulatedPendant.audioPages(Array(SimulatedPendant.speech.prefix(20)), firstIndex: 4, startingAt: start)
        try await store.save((partial + full).map(stored), from: source)
        let recording = try #require(try await store.recordings().first)
        #expect(abs(recording.duration - 1.44) < 0.001)
        #expect(try await store.opusPackets(in: recording).count == 72)
    }

    @Test func survivesReopening() async throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let url = folder.appending(path: "pages.sqlite")
        try await PageStore(url: url).save(twoConversations().map(stored), from: source)
        #expect(try await PageStore(url: url).recordings().count == 2)
    }

    @Test func flagsEncryptedAudio() async throws {
        let store = try PageStore(url: nil)
        try await store.save([stored(SimulatedPendant.encryptedPage(1, at: start))], from: source)
        let recording = try #require(try await store.recordings().first)
        #expect(recording.hasEncryptedAudio)
        #expect(recording.duration == 0)
    }

    @Test func keepsUndecodableAndEmptyPages() async throws {
        let store = try PageStore(url: nil)
        let pages = [Data([0xff]), Data()].enumerated().map { StoredPage(session: 1, run: 1, index: $0, body: $1) }
        try await store.save(pages, from: source)
        #expect(try await store.savedPageIndexes(from: source) == IndexSet(0...1))
        #expect(try await store.recordings().isEmpty)
    }

    @Test func recordingWithoutAClockHasNoDate() async throws {
        let store = try PageStore(url: nil)
        let pages = SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 0, startingAt: Date(timeIntervalSince1970: 75))
        try await store.save(pages.map(stored), from: source)
        #expect(try await store.recordings().first?.startedAt == nil)
    }

    @Test func exportedAudioIsPlayable() throws {
        let url = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).caf")
        defer { try? FileManager.default.removeItem(at: url) }
        try OpusFile.write(SimulatedPendant.speech, to: url)
        let file = try AVAudioFile(forReading: url)
        let buffer = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)))
        try file.read(into: buffer)
        #expect(buffer.frameLength == 587 * 320)
        let samples = UnsafeBufferPointer(start: buffer.floatChannelData![0], count: Int(buffer.frameLength))
        let loudness = sqrt(samples.reduce(0) { $0 + $1 * $1 } / Float(samples.count))
        #expect(loudness > 0.1)
    }
}
