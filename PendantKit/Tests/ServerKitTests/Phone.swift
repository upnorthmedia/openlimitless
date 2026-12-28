import CryptoKit
import Foundation
import Observation
import os
import PendantSimulator
import Testing
@testable import PendantKit
@testable import ServerKit

let recordedFrom = Date(timeIntervalSince1970: 1_798_000_000)
let source = PageStore.Source(deviceID: 0x51, storageInstance: 7)
/// Three conversations with idle pages between them: 282 finished pages and the one being written.
/// The first upload holds the two older conversations and part of the newest.
let threeConversations = SimulatedPendant.demo(now: recordedFrom).storedPages

func idlePages(_ indexes: Range<Int>) -> [SimulatedPendant.Page] {
    indexes.map { SimulatedPendant.telemetryPage($0, at: recordedFrom.addingTimeInterval(Double($0) * 60)) }
}

/// What the server should hold for a page, worked out from the pendant's own bytes.
func onServer(_ page: SimulatedPendant.Page) -> PageServer.Page {
    PageServer.Page(
        pendant: "81", storageInstance: "7", index: page.index,
        sha256: SHA256.hash(data: page.body).map { String(format: "%02x", $0) }.joined()
    )
}

func onServer(_ pages: some Sequence<SimulatedPendant.Page>) -> [PageServer.Page: Data] {
    Dictionary(uniqueKeysWithValues: pages.map { (onServer($0), $0.body) })
}

/// `pages.sqlite` as a phone has it once it saved and listed some pages, made once for each set of pages.
/// Saving decodes every page, and the first list decodes each one with audio again to note its times.
/// Repeated in each test, that kept the processor busy for so long that other tests missed their deadlines.
@MainActor private enum PagesFile {
    private static var files: [[Int: Data]: Task<Data, any Error>] = [:]

    static func holding(_ pages: [SimulatedPendant.Page]) async throws -> Data {
        let key = Dictionary(uniqueKeysWithValues: pages.map { ($0.index, $0.body) })
        let file = files[key] ?? Task {
            let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
            defer { try? FileManager.default.removeItem(at: folder) }
            let url = folder.appending(path: "pages.sqlite")
            let store = try PageStore(url: url)
            try await store.save(pages.map { StoredPage(session: 1, run: 1, index: $0.index, body: $0.body) }, from: source)
            _ = try await store.recordings()
            // Moves what is still in the log beside the file into it, so that a copy of the file has everything.
            var isBusy: Int?
            try SQLiteFile(url, readOnly: false).run("PRAGMA wal_checkpoint(TRUNCATE)") {
                isBusy = $0.integer(0)
                return true
            }
            try #require(isBusy == 0)
            return try Data(contentsOf: url)
        }
        files[key] = file
        return try await file.value
    }
}

/// The saved pages, the pairing and the backup of one iPhone.
@MainActor final class Phone {
    let folder: URL
    let store: PageStore
    let connection: ServerConnection
    let network: AsyncStream<Bool>.Continuation
    let backup: Backup
    let deletions: Deletions
    let cache: TranscriptCache
    let copies: TemporaryCopies
    /// How far this phone's clock is ahead.
    let ahead = OSAllocatedUnfairLock(initialState: TimeInterval(0))
    let recordings: [Recording]
    /// The one it is paired with, or could reach if it were.
    let server: PageServer
    private var relaunches: [Backup] = []

    var pagesFile: URL { folder.appending(path: "pages.sqlite") }
    var backupFile: URL { folder.appending(path: "backup.sqlite") }
    /// The requests written for iOS to send. Nil if there never were any.
    var filesOnTheirWay: [String]? { try? FileManager.default.contentsOfDirectory(atPath: uploadsFolder.path) }
    var uploadsFolder: URL { folder.appending(path: "uploads") }

    /// What is left after its pages were saved by an earlier launch.
    private let holdsFolder: Bool

    /// - Parameter firstRetry: long unless the test is about trying again.
    init(
        _ pages: [SimulatedPendant.Page], pairedWith server: PageServer?, firstRetry: Duration = .seconds(3600),
        handsOver: Bool = false, folder earlier: URL? = nil
    ) async throws {
        folder = earlier ?? FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        holdsFolder = earlier == nil
        self.server = server ?? PageServer()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        if earlier == nil { try await PagesFile.holding(pages).write(to: folder.appending(path: "pages.sqlite")) }
        store = try PageStore(url: folder.appending(path: "pages.sqlite"))
        recordings = try await store.recordings()
        connection = ServerConnection(storage: StandInStorage(), deviceName: "iPhone", appVersion: "0.1", session: self.server.http.session)
        if let server { try await connection.pair(with: PairingLink(address: server.http.address, code: "Kx7Qw9Tb")) }
        (backup, network) = Self.backup(folder, connection, firstRetry, handsOver ? self.server.http.session.configuration : nil)
        cache = TranscriptCache(folder: folder.appending(path: "Transcripts"))
        copies = TemporaryCopies(folder: folder)
        deletions = Deletions(store: store, server: connection, backup: backup, cache: cache, copies: copies, now: { [ahead] in
            .now + ahead.withLock { $0 }
        })
        // As the app does when its list may have changed.
        deletions.listChanged = { [backup] in await backup.refresh() }
        LeavesNothingRunning.phones?.all.append(self)
    }

    deinit { if holdsFolder { try? FileManager.default.removeItem(at: folder) } }

    /// The app after it was closed and opened again, with its deletions. This one has to stay until the test ends.
    func reopened() async throws -> Phone {
        await shutDown()
        return try await Phone([], pairedWith: server, folder: folder)
    }

    /// The pendant answered that its oldest page is this one, so it has cleared those before it.
    func pendantHasCleared(before page: Int) async throws {
        try await store.heard(.init(oldestPage: page, newestPage: 10_000, freePages: 1, totalPages: 95_232), from: source)
        await deletions.tidy()
    }

    /// Whether anything this app keeps has these bytes in it.
    func holds(_ bytes: Data) throws -> Bool {
        let files = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: [.isRegularFileKey])
        while let file = files?.nextObject() as? URL {
            if (try? Data(contentsOf: file))?.range(of: bytes) != nil { return true }
        }
        return false
    }

    private static func backup(
        _ folder: URL, _ connection: ServerConnection, _ firstRetry: Duration, _ uploads: URLSessionConfiguration?
    ) -> (Backup, AsyncStream<Bool>.Continuation) {
        let (changes, network) = AsyncStream<Bool>.makeStream()
        let backup = Backup(
            pages: folder.appending(path: "pages.sqlite"), ledger: folder.appending(path: "backup.sqlite"), server: connection,
            uploads: uploads.map { BackgroundUploads(configuration: $0, folder: folder.appending(path: "uploads")) },
            network: changes, firstRetry: firstRetry
        )
        return (backup, network)
    }

    /// The app after it was closed and opened again: the same files, and nothing it had in memory.
    func relaunched(firstRetry: Duration = .seconds(3600)) -> Backup {
        let (backup, _) = Self.backup(folder, connection, firstRetry, nil)
        relaunches.append(backup)
        return backup
    }

    func shutDown() async {
        for backup in [backup] + relaunches {
            // In front, it would try again after what is cancelled here.
            backup.isInForeground = false
            backup.run?.cancel()
            await backup.run?.value
            await backup.uploads?.cancelAll()
        }
    }

    func save(_ pages: [SimulatedPendant.Page]) async throws {
        try await store.save(pages.map { StoredPage(session: 1, run: 1, index: $0.index, body: $0.body) }, from: source)
    }

    func edit(_ sql: String) throws { try SQLiteFile(pagesFile, readOnly: false).run(sql) }

    func rows(of pages: [SimulatedPendant.Page]) throws -> IndexSet {
        var rows = IndexSet()
        for page in pages {
            try SQLiteFile(pagesFile, readOnly: true).run("SELECT rowid FROM page WHERE page_index = \(page.index)") {
                rows.insert($0.integer(0))
                return true
            }
        }
        return rows
    }

    /// iOS hands over what the server answered to an upload it was given for these pages a while ago.
    func getLateAnswer(_ status: PagesUploadAnswer.Status, to pages: [SimulatedPendant.Page]) async throws {
        guard case .paired(let pairing) = connection.state else { return }
        let answer: [String: Any] = [
            "restore_id": pairing.server.restoreId, "results": pages.map { _ in ["status": status.rawValue] },
        ]
        let response = HTTPURLResponse(url: try server.http.address.url, statusCode: 200, httpVersion: nil, headerFields: nil)
        await backup.receive(.answered(
            .init(rows: try rows(of: pages), deviceId: pairing.device.id, file: ""),
            try JSONSerialization.data(withJSONObject: answer), try #require(response)
        ))
    }

    var status: BackupStatus? { backup.status(of: recordings) }

    /// Brings the app to the front and leaves nothing running.
    func finishBackup() async {
        backup.isInForeground = true
        await statuses(until: isBackedUp)
        await backup.run?.value
    }

    /// Every status shown, one after another, up to the first that fits.
    @discardableResult
    func statuses(until fits: (BackupStatus?) -> Bool) async -> [BackupStatus?] {
        var shown = [status]
        while !fits(shown.last!), !Task.isCancelled {
            let last = shown.last!
            await wait { status != last }
            shown.append(status)
        }
        return shown
    }

    /// Looks each time something the condition read has changed.
    func wait(until condition: () -> Bool) async {
        while !Task.isCancelled {
            let (changes, change) = AsyncStream<Void>.makeStream()
            if withObservationTracking(condition, onChange: { change.yield() }) { return }
            for await _ in changes { break }
        }
    }
}

/// Shuts a test's phones down before the test counts as over, also when it failed. A backup that goes
/// on would send to a stand-in server that is gone, and what that does can end the whole test run.
struct LeavesNothingRunning: SuiteTrait, TestTrait, TestScoping {
    @MainActor final class Phones {
        var all: [Phone] = []
        nonisolated init() {}
    }
    @TaskLocal static var phones: Phones?

    /// Once around each test, not once around the suite.
    var isRecursive: Bool { true }

    func provideScope(for test: Test, testCase: Test.Case?, performing function: @Sendable () async throws -> Void) async throws {
        let phones = Phones()
        var failure: (any Error)?
        do { try await Self.$phones.withValue(phones) { try await function() } } catch { failure = error }
        for phone in await phones.all { await phone.shutDown() }
        if let failure { throw failure }
    }
}

func isBackedUp(_ status: BackupStatus?) -> Bool {
    if case .backedUp = status { true } else { false }
}
