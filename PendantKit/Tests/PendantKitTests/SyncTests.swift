import AVFoundation
import Foundation
import PendantSimulator
import SQLite3
import Synchronization
import Testing
@testable import PendantKit

let start = Date(timeIntervalSince1970: 1_798_000_000)
let source = PageStore.Source(deviceID: 0x51, storageInstance: 7)

/// 9 audio pages, 5 idle pages, 9 more audio pages an hour later, and page 23, which the
/// pendant is still writing.
func twoConversations() -> [SimulatedPendant.Page] {
    SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 0, startingAt: start)
        + (9..<14).map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
        + SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 14, startingAt: start.addingTimeInterval(3600))
        + [SimulatedPendant.telemetryPage(23, at: start.addingTimeInterval(4000))]
}

func stored(_ page: SimulatedPendant.Page) -> StoredPage {
    StoredPage(session: 1, run: 1, index: page.index, body: page.body)
}

/// A second connection to the saved pages, for looking at them and getting in the way
/// the way another process or a failing disk would.
final class Database {
    private var handle: OpaquePointer?

    init(_ url: URL) {
        sqlite3_open_v2(url.path, &handle, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, nil)
    }

    deinit { sqlite3_close(handle) }

    @discardableResult func execute(_ sql: String) -> Bool {
        sqlite3_exec(handle, sql, nil, nil, nil) == SQLITE_OK
    }

    func count(_ sql: String, _ blob: Data = Data()) -> Int {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(handle, sql, -1, &statement, nil) == SQLITE_OK else { return -1 }
        defer { sqlite3_finalize(statement) }
        _ = blob.withUnsafeBytes {
            sqlite3_bind_blob(statement, 1, $0.baseAddress, Int32($0.count), unsafeBitCast(-1, to: sqlite3_destructor_type.self))
        }
        if blob.isEmpty { sqlite3_bind_zeroblob(statement, 1, 0) }
        return sqlite3_step(statement) == SQLITE_ROW ? Int(sqlite3_column_int64(statement, 0)) : -1
    }
}

/// The folder saved pages live in, removed when the last app using it goes away.
final class Folder {
    let url = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
    var database: URL { url.appending(path: "pages.sqlite") }
    deinit { try? FileManager.default.removeItem(at: url) }
}

/// The time the app goes by, which moves only when a test says so.
final class TestClock: Sendable {
    private let time = Mutex(start)
    var now: Date { time.withLock { $0 } }
    func advance(hours: Double) { time.withLock { $0 += hours * 3600 } }
}

/// The app's sync engine, a simulated pendant and saved pages on disk.
final class Harness {
    let pendant: SimulatedPendant
    let store: PageStore
    let session: PendantSession
    /// Nil when pages are only kept in memory.
    let database: URL?
    let clock: TestClock
    private let folder: Folder
    private let timeout: Duration
    private let earlierDeletions: [SimulatedPendant.Deletion]
    private let task: Task<Void, Never>
    private var snapshots: AsyncStream<PendantSnapshot>.Iterator
    private var lastOutcome: PendantSnapshot.Sync?
    private(set) var lastProgress: PendantSnapshot.Sync?
    private(set) var lastSnapshot = PendantSnapshot()

    convenience init(
        _ pages: [SimulatedPendant.Page], faults: SimulatedPendant.Faults = .init(),
        timeout: Duration = .milliseconds(300), onDisk: Bool = true, pageInterval: TimeInterval = 0
    ) throws {
        let pendant = SimulatedPendant(pages: pages, faults: faults, pageInterval: pageInterval)
        try self.init(pendant, Folder(), TestClock(), timeout: timeout, onDisk: onDisk, earlier: [])
    }

    private init(
        _ pendant: SimulatedPendant, _ folder: Folder, _ clock: TestClock, timeout: Duration, onDisk: Bool,
        earlier: [SimulatedPendant.Deletion]
    ) throws {
        self.pendant = pendant
        self.folder = folder
        self.clock = clock
        self.timeout = timeout
        earlierDeletions = earlier
        database = onDisk ? folder.database : nil
        store = try PageStore(url: database)
        let session = PendantSession(
            transport: pendant, store: store, replyTimeout: timeout, quietTimeout: timeout, now: { clock.now }
        )
        self.session = session
        snapshots = session.snapshots.makeAsyncIterator()
        task = Task { await session.run() }
    }

    deinit { task.cancel() }

    /// The app after it was closed or crashed and opened again: the same pendant and saved
    /// pages, and nothing that was only in memory.
    /// - Parameter restoringLink: iOS opened it, and hands back the link it kept.
    func relaunched(restoringLink: Bool = false) async throws -> Harness {
        pendant.stop()
        task.cancel()
        await task.value
        let pendant = SimulatedPendant(
            pages: pendant.storedPages, storageInstance: pendant.storageInstance, restoresLink: restoringLink
        )
        // What is left of the old app may still be writing, which keeps the new one out.
        for _ in 0..<50 {
            if let harness = try? Harness(pendant, folder, clock, timeout: timeout, onDisk: true, earlier: deletions) { return harness }
            try await Task.sleep(for: .milliseconds(20))
        }
        return try Harness(pendant, folder, clock, timeout: timeout, onDisk: true, earlier: deletions)
    }

    /// Every page the pendant has freed, across relaunches.
    var deletions: [SimulatedPendant.Deletion] { earlierDeletions + pendant.deletions }

    /// The last page of each request to free storage.
    var freeingRequests: [Int] {
        pendant.receivedCommands.compactMap { command in
            (try? ProtobufMessage(command).message(7)).flatMap { $0 }.map { $0.int(1) ?? 0 }
        }
    }

    /// Runs `action`, then waits for a sync result different from the previous one.
    func outcome(isolation: isolated (any Actor)? = #isolation, _ action: () async -> Void) async -> PendantSnapshot.Sync {
        await action()
        while let snapshot = await snapshots.next(isolation: isolation) {
            lastSnapshot = snapshot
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

    /// Waits until the last sync has this result. The one before a correction can go by unseen.
    func outcome(_ expected: PendantSnapshot.Sync, isolation: isolated (any Actor)? = #isolation) async {
        while lastOutcome != expected, !Task.isCancelled { _ = await outcome {} }
    }

    /// Connects from scratch and waits for the sync that follows, whatever its result.
    func reconnect(isolation: isolated (any Actor)? = #isolation) async -> PendantSnapshot.Sync {
        await session.disconnect()
        lastOutcome = nil
        return await outcome { await session.connect() }
    }

    /// Syncs once more on the same connection and waits for its result, even one like the last.
    func syncAgain(isolation: isolated (any Actor)? = #isolation) async -> PendantSnapshot.Sync {
        lastOutcome = nil
        return await outcome { await session.sync() }
    }

    /// Does something to the link, then waits for the sync that follows once it is ready again.
    func syncWhenReady(isolation: isolated (any Actor)? = #isolation, after action: () -> Void) async -> PendantSnapshot.Sync {
        action()
        while case .finished = await snapshots.next(isolation: isolation)?.sync {}
        lastOutcome = nil
        return await outcome {}
    }

    /// Loses the link and waits until the session has begun to deal with that.
    func loseLink(isolation: isolated (any Actor)? = #isolation) async {
        pendant.dropLink()
        while let snapshot = await snapshots.next(isolation: isolation), snapshot.link != .searching {}
    }

    /// How often the pendant was told to send what it holds.
    var downloads: Int {
        pendant.receivedCommands.count { (try? ProtobufMessage($0).message(8))??.varint(1) == 1 }
    }

    /// Waits for the pendant to have been told so once more than `earlier` times.
    func downloadBegins(after earlier: Int = 0) async throws {
        while downloads <= earlier { try await Task.sleep(for: .milliseconds(5)) }
    }

    /// Fails unless every page the pendant freed is saved on disk, byte for byte, and was
    /// finished when it was freed.
    func expectNothingLost(sourceLocation: SourceLocation = #_sourceLocation) throws {
        let saved = Database(try #require(database, sourceLocation: sourceLocation))
        for deletion in deletions {
            let page = deletion.page
            let copies = saved.count("""
                SELECT count(*) FROM page WHERE body = ? AND device_id = 81
                AND storage_instance = \(deletion.storageInstance) AND page_index = \(page.index)
                """, page.body)
            #expect(copies == 1, "page \(page.index) was freed without being saved", sourceLocation: sourceLocation)
            #expect(!deletion.wasBeingWritten, "page \(page.index) was freed while being written", sourceLocation: sourceLocation)
        }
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

    /// Field numbers of everything the app sends: time, freeing saved pages, transfer mode,
    /// device info, status and the request trailer. Resetting the pendant, erasing its
    /// storage, firmware updates and encryption keys have other numbers.
    @Test func sendsOnlyKnownCommandsAndFreesOnlySavedPages() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        try await Task.sleep(for: .milliseconds(100))
        let commands = try harness.pendant.receivedCommands.map { try ProtobufMessage($0) }
        #expect(Set(commands.flatMap { $0.fields.map(\.number) }) == [6, 7, 8, 14, 21, 30])
        // A request to free storage names its last page and nothing else.
        #expect(try commands.compactMap { try $0.message(7)?.fields.map(\.number) } == [[1]])
        #expect(!harness.deletions.isEmpty)
        try harness.expectNothingLost()
        // The last command returns the pendant to normal recording.
        #expect(try commands.last?.message(8)?.varint(1) == 0)
    }

    @Test func secondSyncFetchesOnlyNewPages() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        harness.pendant.append([SimulatedPendant.telemetryPage(24, at: start.addingTimeInterval(7200))])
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

    /// Pages an earlier version saved are sent again before the pendant can free them.
    @Test func progressMovesWhileThePendantResendsSavedPages() async throws {
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 12
        let harness = try Harness(twoConversations(), faults: faults)
        try await harness.store.save(twoConversations().dropLast().map(stored), from: source)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        #expect(harness.lastProgress == .running(done: 12, total: 23))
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

    @Test func pagesSavedByTheFirstVersionStayPlayableAndUnproven() async throws {
        let folder = Folder()
        let newer = folder.url.appending(path: "newer.sqlite")
        try await PageStore(url: newer).save(twoConversations().map(stored), from: source, finishedBefore: 23)
        #expect(OlderVersion.version1(folder.database, savedBy: newer).count("SELECT count(*) FROM page") == 24)

        for _ in 0..<2 {
            let store = try PageStore(url: folder.database)
            #expect(try await store.recordings().count == 2)
            #expect(try await store.savedPageIndexes(from: source) == IndexSet(0...23))
            #expect(try await store.provenPageIndexes(from: source).isEmpty)
        }
        let store = try PageStore(url: folder.database)
        try await store.save(twoConversations().map(stored), from: source, finishedBefore: 23)
        #expect(try await store.provenPageIndexes(from: source) == IndexSet(0...22))
    }

    /// Speech split over a page that is quiet until its last packet and the pages after it.
    private static let lateSpeech: [StoredPage] = {
        let speech = SimulatedPendant.speech, quiet = 322_800
        var page = ProtobufWriter()
        page.varint(1, UInt64(start.timeIntervalSince1970 * 1000) - UInt64(quiet))
        page.message(3) {
            $0.varint(1, UInt64(quiet))
            $0.message(2) { $0.bytes(4, speech[0]) }
        }
        let rest = SimulatedPendant.audioPages(
            Array(speech.dropFirst()), firstIndex: 1, startingAt: start.addingTimeInterval(0.021)
        )
        return [StoredPage(session: 1, run: 1, index: 0, body: page.data)] + rest.map(stored)
    }()

    @Test func pagesSavedBeforeTheirSoundWasNotedAreReadOnceAndStayAsTheyWere() async throws {
        let folder = Folder()
        let pages = Self.lateSpeech
        let newer = folder.url.appending(path: "newer.sqlite")
        try await PageStore(url: newer).save(pages, from: source, finishedBefore: pages.count)
        let database = OlderVersion.version2(folder.database, savedBy: newer)
        #expect(database.count("SELECT count(*) FROM page_sound") == 0)
        #expect(database.execute("CREATE TABLE saved AS SELECT rowid AS row, * FROM page"))

        for _ in 0..<2 {
            let store = try PageStore(url: folder.database)
            let recording = try #require(try await store.recordings().first)
            #expect(try await store.recordings() == [recording])
            #expect(recording.pages == 0...pages.count - 1)
            #expect(recording.startedAt == start)
            #expect(try await store.opusPackets(in: recording) == SimulatedPendant.speech)
            #expect(try await store.provenPageIndexes(from: source) == IndexSet(0..<pages.count))
            #expect(database.count("SELECT count(*) FROM page_times") == pages.count)
        }
        #expect(database.count("SELECT count(*) FROM (SELECT rowid, * FROM page INTERSECT SELECT * FROM saved)") == pages.count)

        // The second list came from the notes, not from reading every page again.
        #expect(database.execute("UPDATE page_times SET from_ms = from_ms + 5000, to_ms = to_ms + 5000"))
        #expect(try await PageStore(url: folder.database).recordings().first?.startedAt == start.addingTimeInterval(5))
    }

    @Test func aPhoneThatCannotNoteTheSoundStillListsRecordings() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(Self.lateSpeech, from: source)
        let database = Database(folder.database)
        #expect(database.execute("CREATE TRIGGER full BEFORE INSERT ON page_times BEGIN SELECT RAISE(ABORT, 'full'); END"))
        for _ in 0..<2 { #expect(try await store.recordings().map(\.startedAt) == [start]) }
        #expect(database.count("SELECT count(*) FROM page_times") == 0)
        // Nor does it get in the way of saving the next pages.
        try await store.save(Self.lateSpeech, from: source, finishedBefore: 100)
        #expect(!(try await store.provenPageIndexes(from: source).isEmpty))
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
