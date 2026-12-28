import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

private func idlePages(_ indexes: Range<Int>) -> [SimulatedPendant.Page] {
    indexes.map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
}

/// The app's sync engine with its sync history on disk, against a simulated pendant.
/// The pendant's own updates start syncs without resting first, unless a test says so,
/// so each test decides when one arrives.
private final class App {
    let pendant: SimulatedPendant
    let store: PageStore
    let session: PendantSession
    let history: SyncHistory
    let historyFile: URL
    let folder: Folder
    private let timeout: Duration
    private let quietTimeout: Duration
    private let task: Task<Void, Never>
    private var changes: AsyncStream<[SyncRecord]>.Iterator
    private var snapshots: AsyncStream<PendantSnapshot>.Iterator
    private var lastSnapshot = PendantSnapshot()
    /// Ended syncs already handed to the test, and those of earlier apps.
    private var reported: Set<UUID>

    convenience init(
        _ pages: [SimulatedPendant.Page], faults: SimulatedPendant.Faults = .init(),
        timeout: Duration = .milliseconds(300), quietTimeout: Duration? = nil,
        pacing: UpdatePacing = UpdatePacing(minimumRest: .zero, restPerSyncDuration: 0)
    ) throws {
        try self.init(
            SimulatedPendant(pages: pages, faults: faults), Folder(),
            timeout: timeout, quietTimeout: quietTimeout ?? timeout, pacing: pacing
        )
    }

    private init(
        _ pendant: SimulatedPendant, _ folder: Folder, timeout: Duration, quietTimeout: Duration, pacing: UpdatePacing
    ) throws {
        self.pendant = pendant
        self.folder = folder
        self.timeout = timeout
        self.quietTimeout = quietTimeout
        historyFile = folder.url.appending(path: "sync-history.json")
        store = try PageStore(url: folder.database)
        history = SyncHistory(url: historyFile)
        reported = Set(history.records.map(\.id))
        let session = PendantSession(
            transport: pendant, store: store, replyTimeout: timeout, quietTimeout: quietTimeout,
            history: history, updatePacing: pacing
        )
        self.session = session
        changes = history.changes.makeAsyncIterator()
        snapshots = session.snapshots.makeAsyncIterator()
        task = Task { await session.run() }
    }

    deinit { task.cancel() }

    /// iOS ended the app and started it again: the same pendant, saved pages and history
    /// file, nothing that was only in memory, and the link to the pendant handed back.
    func startedAgainByTheSystem() async throws -> App {
        pendant.stop()
        task.cancel()
        await task.value
        let pendant = SimulatedPendant(
            pages: pendant.storedPages, storageInstance: pendant.storageInstance, restoresLink: true
        )
        let pacing = UpdatePacing(minimumRest: .zero, restPerSyncDuration: 0)
        // What is left of the old app may still be writing, which keeps the new one out.
        for _ in 0..<50 {
            if let app = try? App(pendant, folder, timeout: timeout, quietTimeout: quietTimeout, pacing: pacing) {
                return app
            }
            try await Task.sleep(for: .milliseconds(20))
        }
        return try App(pendant, folder, timeout: timeout, quietTimeout: quietTimeout, pacing: pacing)
    }

    /// How many times the pendant was told to send what it holds.
    var downloads: Int {
        pendant.receivedCommands.count { (try? ProtobufMessage($0).message(8))??.varint(1) == 1 }
    }

    /// The next sync to end, oldest first.
    func endedSync(isolation: isolated (any Actor)? = #isolation) async throws -> SyncRecord {
        while true {
            if let record = history.records.last(where: { $0.ending != nil && !reported.contains($0.id) }) {
                reported.insert(record.id)
                return record
            }
            _ = try #require(await changes.next(isolation: isolation))
        }
    }

    /// Waits for the newest sync in the history to look like this.
    func newestSync(
        isolation: isolated (any Actor)? = #isolation, where matches: (SyncRecord) -> Bool
    ) async throws -> SyncRecord {
        while true {
            if let record = history.records.first, matches(record) { return record }
            _ = try #require(await changes.next(isolation: isolation))
        }
    }

    /// Waits for the app to show this about the pendant.
    func shows(isolation: isolated (any Actor)? = #isolation, _ matches: (PendantSnapshot) -> Bool) async throws {
        while !matches(lastSnapshot) {
            lastSnapshot = try #require(await snapshots.next(isolation: isolation))
        }
    }

    /// Waits for the pendant to have heard this many commands. It answers each as it hears it.
    func pendantHears(_ count: Int) async throws {
        while pendant.receivedCommands.count < count { try await Task.sleep(for: .milliseconds(5)) }
    }
}

/// The roadmap's "Background sync from the pendant": with the app in the background,
/// recordings keep moving to the phone. A sync starts by itself when the pendant has new
/// finished pages, and the app comes back for the pendant after the system ends it.
@Suite(.timeLimit(.minutes(1))) struct BackgroundSyncTests {
    /// The approved plan's "no sync for a day" would be a false alarm about a pendant that lies next to the
    /// iPhone with nothing new on it.
    @Test func aLookThatFindsNothingNewCountsAsASync() async throws {
        let app = try App(twoConversations())
        await app.session.connect()
        _ = try await app.endedSync()
        var last: Date?
        try await app.shows { last = $0.lastSyncedAt; return last != nil }
        // With what it holds, a report says by itself that nothing is new. Without, the app has to ask.
        for withStorage in [true, false] {
            let before = try #require(last)
            app.pendant.reportStatus(withStorage: withStorage)
            try await app.shows { last = $0.lastSyncedAt; return last ?? before > before }
        }
        #expect(app.history.records.count == 1)
    }

    /// The same alert, and the widget's last sync: the pages a failed sync left behind are only on the pendant.
    /// - Parameter withStorage: whether the report says by itself that nothing is newer, or the app has to ask.
    @Test(arguments: [true, false]) func afterAFailedSyncALookThatFindsNothingNewerDoesNotCount(withStorage: Bool) async throws {
        let app = try App(twoConversations())
        await app.session.connect()
        _ = try await app.endedSync()
        var last: Date?
        try await app.shows { last = $0.lastSyncedAt; return last != nil }
        let synced = last

        // Page 23 is finished, and the pendant goes quiet before the oldest page it still has.
        app.pendant.append(idlePages(24..<25))
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 15
        app.pendant.setFaults(faults)
        await app.session.sync(.manual)
        try await app.shows { if case .failed = $0.sync { true } else { false } }

        app.pendant.setFaults(.init())
        let heard = app.pendant.receivedCommands.count
        app.pendant.reportStatus(withStorage: withStorage)
        if !withStorage { try await app.pendantHears(heard + 2) }
        // The app hears of the lost link last, after all that the pendant said.
        app.pendant.dropLink()
        try await app.shows { last = $0.lastSyncedAt; return $0.link == .searching }
        #expect(last == synced)
        #expect(app.downloads == 2)
    }

    /// The approved plan's "sync now" for Siri, which answers how the sync went that it was asked for. The one
    /// before may have failed, and how it did is still there to read.
    @Test func aSyncIsOverOnlyOnceItHasEndedItself() async throws {
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 0
        let app = try App(twoConversations(), faults: faults)
        await app.session.connect()
        try await app.shows { if case .failed = $0.sync { true } else { false } }

        app.pendant.setFaults(.init())
        let failed = try #require(await app.session.sync(.manual))
        var ending: PendantSnapshot.Sync?
        try await app.shows { ending = $0.sync; return $0.syncsEnded > failed }
        #expect(ending == .finished(SyncSummary(newPages: 23, missingPages: 0)))

        // Nobody waits forever for one that the person ends by disconnecting.
        app.pendant.setFaults(faults)
        let finished = try #require(await app.session.sync(.manual))
        await app.session.disconnect()
        try await app.shows { $0.syncsEnded > finished }
        #expect(await app.session.sync(.manual) == nil)
    }

    @Test func aPendantUpdateCopiesNewPagesInTheBackground() async throws {
        let app = try App(twoConversations())
        await app.session.connect()
        let first = try await app.endedSync()
        #expect(first.trigger == .connected)
        #expect(!first.inBackground)
        #expect(first.pagesCopied == 23)
        // The pendant keeps its 8 newest finished pages, 15 to 22, and frees the 15 before.
        #expect(first.pagesFreed == 15)
        #expect(first.ending == .finished(missingPages: 0))

        await app.session.setInBackground(true)
        // Page 23 is finished once the pendant starts page 24.
        app.pendant.append(idlePages(24..<25))
        app.pendant.reportStatus()
        let second = try await app.endedSync()
        #expect(second.trigger == .pendantUpdate)
        #expect(second.inBackground)
        #expect(second.pagesCopied == 1)
        #expect(second.ending == .finished(missingPages: 0))
        #expect(try await app.store.savedPageIndexes(from: source) == IndexSet(0...23))
    }

    /// The pendant sends everything it holds on each download, so an update that shows no
    /// page finished since the last sync starts none, even with a page still wanted.
    @Test func anUpdateWithNoNewFinishedPageStartsNoDownload() async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [5]
        let app = try App(twoConversations(), faults: faults)
        await app.session.connect()
        let first = try await app.endedSync()
        #expect(first.pagesCopied == 22)
        #expect(first.ending == .finished(missingPages: 1))

        // This update leaves out what the pendant holds, so the app asks: two commands.
        let heard = app.pendant.receivedCommands.count
        app.pendant.reportStatus(withStorage: false)
        try await app.pendantHears(heard + 2)

        app.pendant.append(idlePages(24..<25))
        app.pendant.reportStatus()
        let second = try await app.endedSync()
        #expect(second.trigger == .pendantUpdate)
        #expect(second.pagesCopied == 1)
        #expect(app.downloads == 2)
        #expect(app.history.records.count == 2)
    }

    /// From the plan: background syncs start from the pendant's own status updates, but a
    /// download begins only from the answer to this app's own request.
    @Test func onlyAnAnswerToTheAppsOwnRequestStartsADownload() async throws {
        // The app waits a long time for an answer before giving up.
        let app = try App(twoConversations(), timeout: .seconds(40))
        await app.session.connect()
        _ = try await app.endedSync()

        // The pendant says it has a new finished page and answers nothing it is asked.
        var faults = SimulatedPendant.Faults()
        faults.unansweredRequests = [.info, .status]
        app.pendant.setFaults(faults)
        let heard = app.pendant.receivedCommands.count
        app.pendant.append(idlePages(24..<25))
        app.pendant.reportStatus()
        try await app.pendantHears(heard + 2)
        // It says so again while the app waits for its answer, and once more with page 25,
        // which shows that the app has dealt with the report before.
        app.pendant.reportStatus()
        app.pendant.append(idlePages(25..<26))
        app.pendant.reportStatus()
        try await app.shows { $0.storage?.newestPage == 25 }
        #expect(app.downloads == 1)

        // The link drops, and when it is back the pendant answers.
        app.pendant.setFaults(.init())
        app.pendant.dropLink()
        let unanswered = try await app.endedSync()
        #expect(unanswered.trigger == .pendantUpdate)
        #expect(unanswered.pagesCopied == 0)
        #expect(try await app.store.savedPageIndexes(from: source) == IndexSet(0...22))
        app.pendant.start()
        let answered = try await app.endedSync()
        #expect(answered.trigger == .connected)
        #expect(answered.pagesCopied == 2)
        #expect(answered.ending == .finished(missingPages: 0))
        #expect(app.downloads == 2)
    }

    /// The existing safety tests keep a pendant that leaves the request out of its answers
    /// copied. Its reports could as well be its own updates, so they count only after it
    /// has had the whole reply time to send an answer that names the request.
    @Test func answersThatNameNoRequestStartTheDownloadOnlyAfterTheReplyTime() async throws {
        var faults = SimulatedPendant.Faults()
        faults.unnamedReplies = [.info, .status]
        // It waits a second for answers. Once pages stop coming, 0.3 seconds end the sync.
        let app = try App(twoConversations(), faults: faults, timeout: .seconds(1), quietTimeout: .milliseconds(300))
        await app.session.connect()
        let record = try await app.endedSync()
        #expect(record.pagesCopied == 23)
        let took = try #require(record.endedAt).timeIntervalSince(record.startedAt)
        // Without the wait for answers, the whole sync is over in little more than 0.3 seconds.
        #expect(took > 0.8)
    }

    /// A trigger arriving mid-sync: a second download would make the pendant start the
    /// first one over, so the update waits for the pendant's next one.
    @Test func anUpdateDuringASyncStartsNoSecondDownload() async throws {
        // Pages 23, 24 and 25 finish while the download runs, and the pendant says so each time.
        var faults = SimulatedPendant.Faults()
        faults.newPageBeforePages = [5, 10, 15]
        let app = try App(twoConversations(), faults: faults)
        await app.session.connect()
        let first = try await app.endedSync()
        #expect(first.trigger == .connected)
        #expect(first.pagesCopied == 23)
        #expect(first.ending == .finished(missingPages: 0))
        #expect(app.downloads == 1)

        app.pendant.reportStatus()
        let second = try await app.endedSync()
        #expect(second.trigger == .pendantUpdate)
        #expect(second.pagesCopied == 3)
        #expect(app.downloads == 2)
        #expect(try await app.store.savedPageIndexes(from: source) == IndexSet(0...25))
    }

    /// A restored connection: iOS ends the app, starts it again in the background and hands
    /// the link back. The history file is what shows afterwards that this happened.
    @Test func aLinkHandedBackAfterTheAppWasEndedSyncsInTheBackground() async throws {
        let ended = try App(twoConversations())
        await ended.session.connect()
        #expect(try await ended.endedSync().trigger == .connected)

        let app = try await ended.startedAgainByTheSystem()
        // The pendant went on recording meanwhile: pages 23 to 25 are finished.
        app.pendant.append(idlePages(24..<27))
        await app.session.setInBackground(true)
        await app.session.connect()
        let record = try await app.endedSync()
        #expect(record.trigger == .restored)
        #expect(record.inBackground)
        #expect(record.pagesCopied == 3)
        #expect(record.ending == .finished(missingPages: 0))
        #expect(app.history.records.map(\.trigger) == [.restored, .connected])
        #expect(SyncHistory(url: app.historyFile).records == app.history.records)
    }

    /// The link is up again within seconds each time, so only this tells the person what is wrong.
    @Test func goesOnSayingThatIOSInterruptsWhileTheLinkComesAndGoes() async throws {
        var faults = SimulatedPendant.Faults()
        faults.isInterrupted = true
        let app = try App(twoConversations())
        app.pendant.setFaults(faults)
        await app.session.connect()
        try await app.shows { $0.link == .connected && $0.isInterrupted }
        app.pendant.dropLink()
        try await app.shows { $0.link == .searching && $0.isInterrupted }
        // Every record so far still gets copied once it is back.
        app.pendant.start()
        #expect(try await app.endedSync().trigger == .connected)
    }

    /// Out of range and back, with nobody opening the app: what the pendant recorded
    /// meanwhile is copied when the link returns.
    @Test func pagesRecordedOutOfRangeAreCopiedWhenTheLinkReturns() async throws {
        let app = try App(twoConversations())
        await app.session.connect()
        _ = try await app.endedSync()
        await app.session.setInBackground(true)

        app.pendant.dropLink()
        try await app.shows { $0.link == .searching }
        // Pages 23 and 24 are finished by the time it is back.
        app.pendant.append(idlePages(24..<26))
        // Back in range, the way a waiting connect request completes on a phone.
        app.pendant.start()
        let record = try await app.endedSync()
        #expect(record.trigger == .connected)
        #expect(record.inBackground)
        #expect(record.pagesCopied == 2)
        #expect(record.ending == .finished(missingPages: 0))
    }

    /// The link goes in the middle of a sync: the history shows how far the sync got, and
    /// the rest is copied when the link returns.
    @Test func aDroppedLinkShowsHowFarTheSyncGotAndTheRestFollowsWhenItReturns() async throws {
        var faults = SimulatedPendant.Faults()
        faults.disconnectBeforePage = 10
        let app = try App(twoConversations(), faults: faults)
        await app.session.setInBackground(true)
        await app.session.connect()
        let cutOff = try await app.endedSync()
        #expect(cutOff.pagesCopied == 10)
        guard case .failed = cutOff.ending else {
            Issue.record("expected the dropped link to fail the sync, not \(String(describing: cutOff.ending))")
            return
        }

        app.pendant.start()
        let rest = try await app.endedSync()
        #expect(rest.trigger == .connected)
        #expect(rest.inBackground)
        #expect(rest.pagesCopied == 13)
        #expect(rest.ending == .finished(missingPages: 0))
    }

    /// "Record how far a background sync gets": what a sync has copied is on disk while it
    /// runs, so when iOS ends the app mid-sync the next start finds it.
    @Test func aSyncCutOffWhenTheAppEndsShowsHowFarItGot() async throws {
        // The pendant goes quiet at page 55, and the app waits a long time before giving up.
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 55
        let app = try App(idlePages(0..<70), faults: faults, timeout: .seconds(40))
        await app.session.setInBackground(true)
        await app.session.connect()
        // Pages are saved 50 at a time.
        let running = try await app.newestSync { $0.pagesCopied == 50 }
        #expect(running.ending == nil)

        // The file as an app ended now would leave it. Opening the one in use would mark
        // the running sync as cut off.
        let left = app.folder.url.appending(path: "left-behind.json")
        try FileManager.default.copyItem(at: app.historyFile, to: left)
        let found = try #require(SyncHistory(url: left).records.first)
        #expect(found.ending == .interrupted)
        #expect(found.pagesCopied == 50)
        #expect(found.inBackground)
        await app.session.disconnect()
    }

    /// A download makes the pendant send everything it holds, so its updates wait after a
    /// sync. Someone asking for a sync does not wait.
    @Test func updatesSoonAfterASyncWait() async throws {
        let app = try App(twoConversations(), pacing: UpdatePacing(minimumRest: .seconds(3600)))
        await app.session.connect()
        _ = try await app.endedSync()
        let heard = app.pendant.receivedCommands.count

        app.pendant.append(idlePages(24..<25))
        app.pendant.reportStatus()
        try await app.shows { $0.storage?.newestPage == 24 }
        // The app finishes with the update before it takes this call.
        await app.session.setInBackground(false)
        #expect(app.pendant.receivedCommands.count == heard)
        #expect(app.history.records.count == 1)

        await app.session.sync(.manual)
        let asked = try await app.endedSync()
        #expect(asked.trigger == .manual)
        #expect(asked.pagesCopied == 1)
    }

    /// A long sync means the pendant had a lot to resend, so the wait after it is ten times
    /// its length, and never under a minute.
    @Test func theWaitGrowsWithTheLastSync() {
        #expect(UpdatePacing().rest(after: .seconds(2)) == .seconds(60))
        #expect(UpdatePacing().rest(after: .seconds(45)) == .seconds(450))
    }
}
