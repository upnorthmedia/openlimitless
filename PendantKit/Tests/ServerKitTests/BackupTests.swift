import CryptoKit
import Foundation
import Observation
import os
import PendantSimulator
import Testing
@testable import PendantKit
@testable import ServerKit

// The intents behind these tests are the roadmap's "Automatic upload, with a clear backed-up
// status", the words DESIGN.md fixes for it, and the README's Safety section: a page counts as
// backed up only when the server has confirmed it, and freeing the pendant never waits for that.

private let start = Date(timeIntervalSince1970: 1_798_000_000)
private let source = PageStore.Source(deviceID: 0x51, storageInstance: 7)
/// Three conversations with idle pages between them: 282 finished pages and the one being written.
/// The first upload holds the two older conversations and part of the newest.
private let threeConversations = SimulatedPendant.demo(now: start).storedPages

private func idlePages(_ indexes: Range<Int>) -> [SimulatedPendant.Page] {
    indexes.map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
}

/// What the server should hold for a page, worked out from the pendant's own bytes.
private func onServer(_ page: SimulatedPendant.Page) -> PageServer.Page {
    PageServer.Page(
        pendant: "81", storageInstance: "7", index: page.index,
        sha256: SHA256.hash(data: page.body).map { String(format: "%02x", $0) }.joined()
    )
}

private func onServer(_ pages: some Sequence<SimulatedPendant.Page>) -> [PageServer.Page: Data] {
    Dictionary(uniqueKeysWithValues: pages.map { (onServer($0), $0.body) })
}

/// The saved pages, the pairing and the backup of one iPhone.
@MainActor private final class Phone {
    let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
    let store: PageStore
    let connection: ServerConnection
    let network: AsyncStream<Bool>.Continuation
    let backup: Backup
    let recordings: [Recording]
    /// The one it is paired with, or could reach if it were.
    let server: PageServer
    private var relaunches: [Backup] = []

    var pagesFile: URL { folder.appending(path: "pages.sqlite") }
    var backupFile: URL { folder.appending(path: "backup.sqlite") }
    /// The requests written for iOS to send. Nil if there never were any.
    var filesOnTheirWay: [String]? { try? FileManager.default.contentsOfDirectory(atPath: uploadsFolder.path) }
    var uploadsFolder: URL { folder.appending(path: "uploads") }

    /// - Parameter firstRetry: long unless the test is about trying again.
    init(
        _ pages: [SimulatedPendant.Page], pairedWith server: PageServer?, firstRetry: Duration = .seconds(3600),
        handsOver: Bool = false
    ) async throws {
        self.server = server ?? PageServer()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        store = try PageStore(url: folder.appending(path: "pages.sqlite"))
        try await store.save(pages.map { StoredPage(session: 1, run: 1, index: $0.index, body: $0.body) }, from: source)
        recordings = try await store.recordings()
        connection = ServerConnection(storage: StandInStorage(), deviceName: "iPhone", appVersion: "0.1", session: self.server.http.session)
        if let server { try await connection.pair(with: PairingLink(address: server.http.address, code: "Kx7Qw9Tb")) }
        (backup, network) = Self.backup(folder, connection, firstRetry, handsOver ? self.server.http.session.configuration : nil)
        LeavesNothingRunning.phones?.all.append(self)
    }

    deinit { try? FileManager.default.removeItem(at: folder) }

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
private struct LeavesNothingRunning: SuiteTrait, TestTrait, TestScoping {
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

private func isBackedUp(_ status: BackupStatus?) -> Bool {
    if case .backedUp = status { true } else { false }
}

private let had500 = BackupProblem.server(.unexpectedAnswer(status: 500))

@MainActor @Suite(.timeLimit(.minutes(1)), LeavesNothingRunning())
struct BackupTests {
    private let server = PageServer()

    // MARK: A backup from start to end

    @Test func whatASyncSavesIsBackedUpByItself() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        phone.backup.isInForeground = true
        let shown = await phone.statuses(until: isBackedUp)

        #expect(server.pages == onServer(threeConversations.dropLast()))
        #expect(phone.recordings.map(phone.backup.state) == [.backedUp, .backedUp, .backedUp])
        #expect(shown.contains { if case .backingUp(done: 0, total: 3, progress: 0) = $0 { true } else { false } })
        #expect(shown.contains { if case .backingUp(done: 2, total: 3, let progress) = $0 { 0 < progress && progress < 1 } else { false } })
        #expect(shown.count(where: isBackedUp) == 1)
    }

    @Test func uploadsStayInTheOrderPagesWereSavedAndWithinTheServersLimits() async throws {
        // An upload may hold 256 pages and 4 MiB. These need more than one for either reason.
        let pages = threeConversations.dropLast() + idlePages(1000..<1600)
        let phone = try await Phone(Array(pages), pairedWith: server)
        await phone.finishBackup()

        #expect(server.uploads.joined().map(\.index) == pages.map(\.index))
        #expect(server.uploads.map(\.count).max() == 256)
        let largest = server.http.requests.map(\.body.count).max() ?? 0
        #expect(500_000 < largest && largest < 1_000_000)
    }

    @Test func aNewPageEndsBackedUpUntilItIsConfirmedToo() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        await phone.finishBackup()

        try await phone.save(idlePages(1000..<1001))
        await phone.backup.refresh()
        #expect(phone.status == .waiting(recordings: 0, for: nil))
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(server.uploads.last == idlePages(1000..<1001).map(onServer))
    }

    // MARK: Nothing counts without the server's answer

    @Test func aLostAnswerIsAskedForAgain() async throws {
        server.fail { upload, _ in upload == 1 ? .answerLost : nil }
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, firstRetry: .milliseconds(10))
        phone.backup.isInForeground = true
        let shown = await phone.statuses(until: isBackedUp)

        #expect(shown.contains(.serverNotReachable(recordings: 3)))
        try #require(server.uploads.count > 1)
        #expect(server.uploads[0] == server.uploads[1])
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    @Test func aServerErrorConfirmsNothing() async throws {
        server.fail { upload, _ in upload == 2 ? .serverError : nil }
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        phone.backup.isInForeground = true
        await phone.statuses { $0 == .waiting(recordings: 1, for: had500) }
        #expect(phone.status == .waiting(recordings: 1, for: had500))
        // Newest first.
        #expect(phone.recordings.map(phone.backup.state) == [.waiting, .backedUp, .backedUp])

        // What was confirmed is on disk, so a relaunch goes on right after it.
        let relaunched = phone.relaunched()
        relaunched.isInForeground = true
        await relaunched.run?.value
        #expect(isBackedUp(relaunched.status(of: phone.recordings)))
        try #require(server.uploads.count == 3)
        #expect(server.uploads[2] == server.uploads[1])
    }

    @Test func theBackupGoesOnByItselfAfterServerErrors() async throws {
        server.fail { upload, _ in upload <= 3 ? .serverError : nil }
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, firstRetry: .milliseconds(10))
        phone.backup.isInForeground = true
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    // MARK: Pages the server refuses

    @Test func aDamagedPageIsReadAgainAndThenReported() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        let damaged = try #require(phone.recordings.last?.pages.lowerBound)
        let good = try #require(threeConversations.first { $0.index == damaged })
        try phone.edit("UPDATE page SET body = x'00' WHERE page_index = \(damaged)")
        phone.backup.isInForeground = true
        await phone.backup.run?.value

        #expect(phone.status == .waiting(recordings: 1, for: .refusedPages))
        #expect(phone.recordings.map(phone.backup.state) == [.backedUp, .backedUp, .waiting])
        #expect(server.uploads.count { $0.contains(onServer(good)) } == 2)
        #expect(server.pages == onServer(threeConversations.dropLast().filter { $0.index != damaged }))

        // A sync that brings the page again repairs the saved copy.
        try await phone.save([good])
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    @Test func theSecondTryReadsThePageFromDiskAgain() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        let page = threeConversations[0]
        try phone.edit("UPDATE page SET body = x'00' WHERE page_index = \(page.index)")
        let file = phone.pagesFile
        server.fail { upload, _ in
            if upload == 1 {
                let hex = page.body.map { String(format: "%02x", $0) }.joined()
                try? SQLiteFile(file, readOnly: false).run("UPDATE page SET body = x'\(hex)' WHERE page_index = \(page.index)")
            }
            return nil
        }
        phone.backup.isInForeground = true
        let shown = await phone.statuses(until: isBackedUp)
        #expect(!shown.contains(.waiting(recordings: 1, for: .refusedPages)))
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    @Test func onceARefusedPageIsStoredAllOthersAreTriedAgain() async throws {
        let pages = idlePages(0..<600)
        let phone = try await Phone(pages, pairedWith: server)
        try phone.edit("UPDATE page SET body = body || x'00'")
        phone.backup.isInForeground = true
        await phone.backup.run?.value
        #expect(phone.status == .waiting(recordings: 0, for: .refusedPages))
        #expect(server.pages.isEmpty)
        // Not every page again each time the app opens, while the server takes none.
        let uploads = server.uploads.count
        phone.backup.start()
        await phone.backup.run?.value
        #expect(server.uploads.count == uploads + 8)

        try await phone.save(pages)
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(pages))
    }

    // MARK: Recordings deleted elsewhere

    /// The rules for deleting say that the phone never counts a deleted page as backed up. One that has
    /// it sends it once, or asks about it when the server was restored since. Undoing brings it back.
    @Test(arguments: [false, true])
    func aDeletedRecordingIsNeverBackedUpNorSentAgainUntilThatIsUndone(wasBackedUp: Bool) async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        let range = try #require(phone.recordings.dropFirst().first?.pages)
        let (deleted, others) = (
            threeConversations.dropLast().filter { range.contains($0.index) },
            threeConversations.dropLast().filter { !range.contains($0.index) }
        )
        if wasBackedUp { await phone.finishBackup() }
        server.delete(deleted.map(onServer))
        if wasBackedUp { server.restore(losing: []) }
        // A phone that sends them again and again would go on until the memory is full.
        server.fail { upload, _ in upload > 20 ? .serverError : nil }
        phone.backup.isInForeground = true
        phone.backup.start()
        await phone.backup.run?.value

        // Each page went up once: a deleted one is no reason to send the ones beside it again.
        try #require(server.uploads.joined().map(\.index).sorted() == threeConversations.dropLast().map(\.index))
        #expect(phone.recordings.map(phone.backup.state) == [.backedUp, .waiting, .backedUp])
        #expect(!isBackedUp(phone.status))
        #expect(server.pages == onServer(others))
        #expect(phone.backup.retry == nil)

        // Each time the app is opened it only asks, and what is new goes up as always.
        let (uploads, checks) = (server.uploads.count, server.checks.count)
        let new = idlePages(1000..<1001)
        try await phone.save(new)
        for backup in [phone.backup, phone.relaunched()] {
            backup.isInForeground = true
            await backup.start().value
        }
        #expect(Array(server.uploads.dropFirst(uploads)) == [new.map(onServer)])
        #expect(Array(server.checks.dropFirst(checks)) == [deleted, deleted].map { $0.map(onServer) })

        server.undo(deleted.map(onServer))
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(phone.recordings.map(phone.backup.state) == [.backedUp, .backedUp, .backedUp])
        #expect(server.pages == onServer(threeConversations.dropLast() + new))
    }

    /// The same rule, when the answer to an upload in the background reaches the app after the app has
    /// been told otherwise. Either can be the newer one, so the server is asked and nothing is sent again.
    @Test(arguments: [PagesUploadAnswer.Status.stored, .deleted])
    func aLateAnswerThatDisagreesMakesThePhoneAskAgain(late: PagesUploadAnswer.Status) async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        let range = try #require(phone.recordings.dropFirst().first?.pages)
        let deleted = threeConversations.dropLast().filter { range.contains($0.index) }
        if late == .deleted { await phone.finishBackup() }
        server.delete(deleted.map(onServer))
        phone.backup.isInForeground = true
        await phone.backup.run?.value

        let (uploads, checks) = (server.uploads.count, server.checks.count)
        try await phone.getLateAnswer(late, to: deleted)
        await phone.backup.run?.value
        #expect(phone.recordings.map(phone.backup.state) == [.backedUp, .waiting, .backedUp])
        #expect(!isBackedUp(phone.status))
        #expect(Array(server.checks.dropFirst(checks)) == [deleted.map(onServer)])
        #expect(server.uploads.count == uploads)

        server.undo(deleted.map(onServer))
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))

        // The server holds them now, so an answer from before that costs one question and no upload.
        let (sent, asked) = (server.uploads.count, server.checks.count)
        try await phone.getLateAnswer(.deleted, to: deleted)
        await phone.backup.run?.value
        #expect(isBackedUp(phone.status))
        #expect(Array(server.checks.dropFirst(asked)) == [deleted.map(onServer)])
        #expect(server.uploads.count == sent)
    }

    /// The same rule, when the late answer arrives while the server is being asked. The check left
    /// first, so what it says may be from before the deletion.
    @Test func aCheckThatALateAnswerOvertookIsMadeAgain() async throws {
        let phone = try await Phone(idlePages(0..<3), pairedWith: server)
        let store = BackupStore(pages: phone.pagesFile, ledger: phone.folder.appending(path: "another.sqlite"))
        let holder = BackupLedger.Holder(serverId: "server-1", ownerId: "owner-1", restoreId: "restore-1")
        func answer(_ status: PagesUploadAnswer.Status) -> PagesUploadAnswer {
            .init(restoreId: "restore-1", results: [.init(status: .stored), .init(status: status), .init(status: .stored)])
        }
        try await store.adopt(holder)
        for status in [PagesUploadAnswer.Status.stored, .deleted] {
            try await store.record(answer(status), to: IndexSet(1...3), from: holder)
        }
        let asked = try #require(try await store.nextQuestion())
        #expect(asked.rows == [2])

        try await store.record(answer(.deleted), to: IndexSet(1...3), from: holder)
        try await store.record(PagesCheckAnswer(restoreId: "restore-1", missing: [], deleted: []), to: asked, from: holder)
        #expect(try await store.snapshot().pendingRows == 1)
        let again = try #require(try await store.nextQuestion())
        #expect(again.rows == [2])

        try await store.record(PagesCheckAnswer(restoreId: "restore-1", missing: [], deleted: [0]), to: again, from: holder)
        #expect(try await store.snapshot().pendingRows == 1)
        #expect(try await store.nextQuestion() == nil)
        #expect(try await store.nextBatch() == nil)
        #expect(try await store.deletedPages().map(\.rows) == [[2]])
    }

    // MARK: A server that lost pages

    @Test func aRestoredServerIsAskedAboutEveryPage() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        phone.backup.isInForeground = true
        guard case .backedUp(let before) = await phone.statuses(until: isBackedUp).last else { return }
        let uploads = server.uploads.count

        let lost = threeConversations[40..<50].map(onServer)
        server.restore(losing: lost)
        phone.backup.start()
        let shown = await phone.statuses { if case .backedUp(let time) = $0 { time > before } else { false } }
        #expect(shown.contains { if case .backingUp = $0 { true } else { false } })
        #expect(server.checks == [threeConversations.dropLast().map(onServer)])
        #expect(Array(server.uploads.dropFirst(uploads)) == [lost])
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    @Test func aRestoreDuringABackupIsNoticed() async throws {
        let server = server
        server.fail { upload, pages in
            // The first upload's pages are gone again by the time the second arrives.
            if upload == 2 { server.restore(losing: server.uploads[0]) }
            return nil
        }
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        phone.backup.isInForeground = true
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    /// Each failed try waits longer than the one before, whatever the server answered in between.
    @Test func aServerThatKeepsChangingItsMindIsLeftAloneForAWhile() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        await phone.finishBackup()
        let uploads = server.uploads.count
        // Ends after ten, or a phone that never pauses would go on until the time limit.
        server.fail { upload, _ in upload <= uploads + 10 ? .otherCopy : nil }
        try await phone.save(idlePages(1000..<1001))
        await phone.backup.start().value

        // Once more at once, as after any restore, and then not before the wait is over.
        #expect(server.uploads.count == uploads + 2)
        #expect(!isBackedUp(phone.status))
    }

    // MARK: Another server, another owner, another phone

    @Test(arguments: [("server-2", "owner-1"), ("server-1", "owner-2")])
    func anotherServerOrOwnerHasConfirmedNothing(id: String, owner: String) async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        await phone.finishBackup()

        let other = PageServer(id: id, owner: owner)
        let address = try other.http.address
        try await phone.connection.pair(with: PairingLink(address: address, code: "Kx7Qw9Tb"))
        #expect(phone.status == nil && phone.backup.confirmedAt == nil)
        other.isAway = true
        phone.backup.start()
        await phone.backup.run?.value
        #expect(phone.status == .serverNotReachable(recordings: 3))
        other.isAway = false
        phone.backup.start()
        await phone.statuses(until: isBackedUp)
        #expect(other.pages == onServer(threeConversations.dropLast()))
    }

    @Test func otherSavedPagesDoNotInheritWhatWasConfirmed() async throws {
        let phone = try await Phone(Array(threeConversations.prefix(30)), pairedWith: server)
        await phone.finishBackup()

        // As after the phone was restored from a backup in which the two files don't match.
        try phone.edit("DELETE FROM page")
        try phone.edit("UPDATE page_row SET last = 0, changes = 0")
        try await phone.save(Array(threeConversations[100..<140]))
        let relaunched = phone.relaunched()
        await relaunched.refresh()
        #expect(!isBackedUp(relaunched.status(of: phone.recordings)))
        relaunched.isInForeground = true
        await relaunched.run?.value
        #expect(isBackedUp(relaunched.status(of: phone.recordings)))
        #expect(server.pages == onServer(threeConversations.prefix(30) + threeConversations[100..<140]))
    }

    /// The backup knows pages by their row, and SQLite gives a new row the number of an erased one.
    @Test func newPagesDoNotReadAsBackedUpAfterTheNewestRecordingIsErased() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        await phone.finishBackup()
        phone.backup.isInForeground = false
        let newest = try #require(phone.recordings.first).pages
        try phone.edit("DELETE FROM page WHERE page_index >= \(newest.lowerBound)")

        let new = idlePages(1000..<1010)
        try await phone.save(new)
        for backup in [phone.backup, phone.relaunched()] {
            await backup.refresh()
            #expect(!isBackedUp(backup.status(of: phone.recordings)))
        }
        phone.backup.isInForeground = true
        await phone.backup.run?.value
        #expect(isBackedUp(phone.status))
        #expect(server.pages == onServer(threeConversations.dropLast() + new))
    }

    @Test func aDamagedBackupFileIsStartedAgain() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        try Data(repeating: 7, count: 8192).write(to: phone.backupFile)
        phone.backup.isInForeground = true
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    // MARK: When nothing can be sent

    @Test(arguments: [false, true])
    func anUnpairedPhoneShowsNothingAndAsksNothing(wasPaired: Bool) async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: wasPaired ? server : nil)
        if wasPaired {
            await phone.finishBackup()
            try phone.connection.disconnect()
            try await phone.save(idlePages(1000..<1001))
        }
        let requests = phone.server.http.requests.count
        phone.backup.isInForeground = true
        phone.network.yield(true)
        phone.backup.start()
        await phone.backup.refresh()
        await phone.backup.run?.value
        #expect(phone.status == nil)
        #expect(phone.recordings.map(phone.backup.state) == [nil, nil, nil])
        #expect(phone.server.http.requests.count == requests)
    }

    @Test func aRevokedPhoneStops() async throws {
        let server = server
        server.fail { _, _ in
            server.revoke()
            return nil
        }
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, firstRetry: .milliseconds(1))
        phone.backup.isInForeground = true
        await phone.backup.run?.value
        #expect(phone.status == .waiting(recordings: 1, for: .server(.deviceRefused)))
        #expect(phone.backup.retry == nil)

        let requests = server.http.requests.count
        phone.backup.start()
        await phone.backup.run?.value
        #expect(phone.status == .waiting(recordings: 1, for: .server(.deviceRefused)))
        #expect(server.http.requests.count == requests)
    }

    @Test func aServerThatIsAwayIsTriedAgainByItself() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, firstRetry: .milliseconds(10))
        server.isAway = true
        phone.backup.isInForeground = true
        await phone.statuses { $0 == .serverNotReachable(recordings: 3) }
        #expect(phone.recordings.map(phone.backup.state) == [.waiting, .waiting, .waiting])
        server.isAway = false
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    @Test func aFinishedBackupStaysFinishedWhenTheServerGoesAway() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, firstRetry: .milliseconds(1))
        phone.backup.isInForeground = true
        await phone.statuses(until: isBackedUp)
        let before = phone.status

        server.isAway = true
        phone.backup.start()
        await phone.backup.run?.value
        #expect(phone.connection.reach == .failed(.notReachable))
        #expect(phone.status == before)
        #expect(phone.backup.retry == nil)
    }

    @Test func aPhoneThatIsBackOnlineGoesOnAtOnce() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        server.isAway = true
        phone.backup.isInForeground = true
        phone.network.yield(false)
        await phone.statuses { $0 == .waiting(recordings: 3, for: .offline) }

        server.isAway = false
        phone.network.yield(true)
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    // MARK: While the app isn't in front

    @Test func leavesItsUploadsToiOS() async throws {
        // More than it hands over at a time.
        let pages = idlePages(0..<7000)
        let phone = try await Phone(pages, pairedWith: server, handsOver: true)
        phone.backup.start()
        await phone.wait { phone.backup.snapshot?.confirmedRows == 24 * 256 }
        #expect(server.uploads.count == 24)

        // iOS says so once it has handed over every answer, which can be before the app waits for it.
        await phone.backup.receive(.finished)
        await phone.backup.finishBackgroundUploads()
        await phone.statuses(until: isBackedUp)
        #expect(server.pages == onServer(pages))
        #expect(phone.filesOnTheirWay == [])
    }

    @Test func theAppTakesItsUploadsBackWhenItIsOpened() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, handsOver: true)
        let (arrivals, arrival) = AsyncStream<Void>.makeStream()
        server.fail { upload, _ in
            if upload == 2 { arrival.finish() }
            return .noAnswer
        }
        phone.backup.start()
        for await _ in arrivals {}
        let uploads = try #require(phone.backup.uploads)
        #expect(await uploads.deliveries().count == 2)
        #expect(phone.filesOnTheirWay?.count == 2)
        // The phone's own backups hold these pages already.
        #expect(try phone.uploadsFolder.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true)

        server.fail { _, _ in nil }
        phone.backup.isInForeground = true
        await phone.statuses(until: isBackedUp)
        #expect(await uploads.deliveries().isEmpty)
        #expect(phone.filesOnTheirWay == [])
        #expect(server.pages == onServer(threeConversations.dropLast()))
    }

    /// "Backup failing" is a day without a confirmation, and iOS hands these over while no backup runs.
    @Test func saysWhenTheServerLastConfirmedAPageWhileOthersWait() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server)
        server.fail { _, _ in .noAnswer }
        await phone.backup.start().value
        #expect(phone.backup.confirmedAt == nil)

        let before = Date.now
        try await phone.getLateAnswer(.stored, to: [threeConversations[0]])
        await phone.backup.run?.value
        #expect(!isBackedUp(phone.status))
        let confirmed = try #require(phone.backup.confirmedAt)
        #expect((before...Date.now).contains(confirmed))
    }

    /// iOS would follow the redirect and take the recordings along, which nobody asked for.
    @Test func handsNothingOverToAnAddressThatRedirects() async throws {
        let phone = try await Phone(threeConversations.dropLast(), pairedWith: server, handsOver: true)
        server.http.answer("GET /v1/me", .redirect(to: "https://elsewhere.example/v1/me"))
        await phone.backup.start().value
        #expect(phone.filesOnTheirWay == nil)
        #expect(server.uploads.isEmpty)
    }

    @Test func stopsWaitingForiOSWhenTimeIsUp() async throws {
        let phone = try await Phone(idlePages(0..<1), pairedWith: server, handsOver: true)
        var isWaiting = true
        let waiting = Task {
            await phone.backup.finishBackgroundUploads()
            isWaiting = false
        }
        await Task.yield()
        #expect(isWaiting)
        waiting.cancel()
        // All of it happens on this actor, so it needs turns and no time.
        for _ in 0..<1000 where isWaiting { await Task.yield() }
        #expect(!isWaiting)
    }

    // MARK: The pendant

    /// The server is only ever told about pages. What the pendant may free is the phone's own proof.
    @Test func freeingThePendantDoesNotWaitForTheServer() async throws {
        server.fail { _, _ in .serverError }
        let phone = try await Phone([], pairedWith: server, firstRetry: .milliseconds(1))
        phone.backup.isInForeground = true
        let pendant = SimulatedPendant(pages: threeConversations)
        let session = PendantSession(transport: pendant, store: phone.store, replyTimeout: .milliseconds(300), quietTimeout: .milliseconds(300))
        let running = Task { await session.run() }
        await session.connect()
        for await snapshot in session.snapshots {
            await phone.backup.refresh()
            phone.backup.start()
            if case .finished = snapshot.sync { break }
        }
        running.cancel()
        await running.value

        // The page being written and the 8 before it stay.
        #expect(pendant.storedPages.map(\.index) == threeConversations.suffix(9).map(\.index))
        #expect(pendant.deletions.map(\.page.index) == threeConversations.dropLast(9).map(\.index))
        #expect(server.pages.isEmpty)
        // The phone keeps every page, and the page database holds nothing of the backup's.
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(threeConversations.dropLast().map(\.index)))
        var tables: [String] = []
        try SQLiteFile(phone.pagesFile, readOnly: true).run("SELECT CAST(name AS BLOB) FROM sqlite_master WHERE type = 'table' ORDER BY name") {
            tables.append(String(decoding: $0.blob(0), as: UTF8.self))
            return true
        }
        #expect(tables == [
            "deletion", "deletion_server", "missed_page", "page", "page_row", "page_times", "pendant_storage", "unnoted_arrival",
        ])
    }
}
