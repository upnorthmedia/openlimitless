import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

private func idlePages(_ indexes: Range<Int>) -> [SimulatedPendant.Page] {
    indexes.map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
}

private func withholding(_ pages: Set<Int>) -> SimulatedPendant.Faults {
    var faults = SimulatedPendant.Faults()
    faults.withheldPages = pages
    return faults
}

private func stopping(at page: Int) -> SimulatedPendant.Faults {
    var faults = SimulatedPendant.Faults()
    faults.stopsAtPage = page
    return faults
}

/// How charged the pendant is, sent without being asked, with a trailer that breaks off.
private func batteryUpdate(trailer: (inout ProtobufWriter) -> Void) -> Data {
    var update = ProtobufWriter()
    update.message(7) { $0.varint(5, 82) }
    trailer(&update)
    return PendantPacket(messageIndex: 9_999, sequence: 0, count: 1, payload: update.data).encoded()
}

extension Harness {
    fileprivate var heldUp: HeldUpAudio? { lastSnapshot.heldUp }

    /// A connection of its own, because the app numbers them by when they began.
    fileprivate func reconnect(hoursLater hours: Double, isolation: isolated (any Actor)? = #isolation) async -> PendantSnapshot.Sync {
        clock.advance(hours: hours)
        return await reconnect()
    }

    /// Rows in the page store's notes about missed pages.
    fileprivate func notes(_ condition: String = "1") throws -> Int {
        Database(try #require(database)).count("SELECT count(*) FROM missed_page WHERE \(condition)")
    }

    /// What a skip could go by now, for one page or for every page the pendant has finished, as in a sync.
    fileprivate func forSkip(_ page: Int? = nil) async throws -> HeldUpAudio? {
        let held = pendant.storedPages.map(\.index)
        return try await store.heldUpAudioForSkip(
            offered: page.map { $0..<$0 + 1 } ?? held[0]..<held[held.count - 1], from: source
        )
    }

    /// How often the app asked the pendant who it is.
    fileprivate var questions: Int {
        pendant.receivedCommands.count { (try? ProtobufMessage($0).bytes(14)) ?? nil != nil }
    }

    /// The pendant sends the page it stops at after all, and the drive takes no write from before the
    /// page comes until the app has given up on it.
    fileprivate func losesALatePage(isolation: isolated (any Actor)? = #isolation) async throws {
        let database = Database(try #require(database))
        #expect(database.execute("BEGIN IMMEDIATE"))
        pendant.sendStoppedPage()
        await outcome(.failed("Could not save recordings: database is locked"))
        #expect(database.execute("ROLLBACK"))
    }
}

/// A thread that is none of Swift's own, for a task that keeps its thread waiting.
private final class OwnThread: TaskExecutor {
    private let queue = DispatchQueue(label: "pendant.tests.busy-store")
    private let mark = DispatchSpecificKey<Void>()

    init() { queue.setSpecific(key: mark, value: ()) }

    var isCurrent: Bool { DispatchQueue.getSpecific(key: mark) != nil }

    func enqueue(_ job: consuming ExecutorJob) {
        let job = UnownedJob(job)
        queue.async { job.runSynchronously(on: self.asUnownedTaskExecutor()) }
    }
}

extension PageStore {
    /// Everyone else has to wait for the store, as they do for a slow drive, from when this returns
    /// until the semaphore it gives is signalled. The store waits on a thread of its own: Swift has
    /// only one for each core, and with all of them waiting, no test can get as far as signalling.
    fileprivate nonisolated func keepBusy() async -> DispatchSemaphore {
        let isFree = DispatchSemaphore(value: 0), thread = OwnThread()
        await withCheckedContinuation { isBusy in
            _ = Task(executorPreference: thread) {
                // A store that is already at work can take this on the thread it has, so ask again.
                while await !self.hold(on: thread, until: isFree, isBusy: isBusy) {
                    try? await Task.sleep(for: .milliseconds(1))
                }
            }
        }
        return isFree
    }

    private func hold(on thread: OwnThread, until isFree: DispatchSemaphore, isBusy: CheckedContinuation<Void, Never>) -> Bool {
        guard thread.isCurrent else { return false }
        isBusy.resume()
        isFree.wait()
        return true
    }
}

extension PendantSession {
    /// The person disconnects before the app has read what just came.
    fileprivate func disconnect(rightAfter arrival: @Sendable () -> Void) async {
        arrival()
        await disconnect()
    }
}

/// The source of these tests is the approved plan for a page the pendant never delivers: count
/// only what proves the pendant left it out, say what is held up, and clear nothing new.
@Suite(.timeLimit(.minutes(1))) struct HeldUpAudioTests {
    // MARK: What counts

    /// "A passed-over page counts once per sync; three misses on one connection count as one connection."
    @Test func aPassedOverPageCountsOnceASync() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 22, missingPages: 1)))
        #expect(harness.heldUp == HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .passedOver, syncs: 1, connections: 1,
            firstMissedAt: start, lastMissedAt: start, isEverythingElseSaved: true
        ))
        harness.clock.advance(hours: 12)
        _ = await harness.syncAgain()
        harness.clock.advance(hours: 13)
        _ = await harness.syncAgain()
        #expect(harness.heldUp == HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .passedOver, syncs: 3, connections: 1,
            firstMissedAt: start, lastMissedAt: start.addingTimeInterval(25 * 3600), isEverythingElseSaved: true
        ))
        #expect(harness.heldUp?.isLasting == false)
        #expect(try harness.notes() == 3)

        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 4)
        #expect(harness.heldUp?.connections == 2)
        #expect(harness.heldUp?.isLasting == true)
    }

    /// "3 misses, 2 connections and 24 hours."
    @Test(arguments: [(3, 2, 24.0, true), (2, 2, 48, false), (3, 1, 48, false), (3, 2, 23.9, false)])
    func lastsOnlyAfterEnoughSyncsConnectionsAndTime(syncs: Int, connections: Int, hours: Double, expected: Bool) {
        let heldUp = HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .passedOver, syncs: syncs, connections: connections,
            firstMissedAt: start, lastMissedAt: start.addingTimeInterval(hours * 3600), isEverythingElseSaved: true
        )
        #expect(heldUp.isLasting == expected)
    }

    /// "The audio held up at 1.44 seconds a page."
    @Test func addsUpEveryPageThatIsHeldUp() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3, 7]))
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.heldUp?.pages == 2)
        #expect(harness.heldUp?.duration == .milliseconds(2880))
        #expect(harness.heldUp?.oldestPage == 3)
    }

    /// "Stopped there: the download ended at the page, the connection stayed up, and the pendant
    /// answered the app's next status request with the same oldest page."
    @Test func aPendantThatStopsAtAPageIsCountedThereAndNowhereAfter() async throws {
        let harness = try Harness(twoConversations(), faults: stopping(at: 3))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 3, missingPages: 20)))
        // From here page 3 is its oldest, and only the start of its newest page arrives.
        #expect(harness.pendant.storedPages.first?.index == 3)
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 0, missingPages: 20)))
        #expect(harness.heldUp == HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .stoppedThere, syncs: 2, connections: 2,
            firstMissedAt: start, lastMissedAt: start.addingTimeInterval(3600), isEverythingElseSaved: false
        ))
        // Page 3 twice, and pages 4 to 22 once, from the last download.
        #expect(try harness.notes("page_index = 3 AND kind = 2") == 2)
        #expect(try harness.notes("page_index > 3 AND kind = 0") == 19)
        #expect(try harness.notes() == 21)
    }

    /// "Everything else is saved" has to be true. An empty page is saved the first time it arrives,
    /// though it is proven only the second time.
    @Test func saysWhetherEverythingElseIsSaved() async throws {
        var pages = twoConversations()
        pages[6] = SimulatedPendant.Page(index: 6, body: Data())
        var faults = withholding([3])
        let harness = try Harness(pages, faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 22, missingPages: 1)))
        #expect(harness.heldUp?.isEverythingElseSaved == true)

        harness.pendant.append(SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 24, startingAt: start.addingTimeInterval(7200)))
        faults.damagedPages = [24]
        harness.pendant.setFaults(faults)
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 8, missingPages: 2)))
        #expect(harness.heldUp?.pages == 1)
        #expect(harness.heldUp?.isEverythingElseSaved == false)
    }

    /// Everything else stays saved when the pendant ends its syncs at a page it only passed over before.
    @Test func aStopAtAPageThatWasPassedOverLeavesTheRestSaved() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        harness.pendant.setFaults(stopping(at: 3))
        _ = await harness.reconnect(hoursLater: 24)
        #expect(harness.heldUp?.shape == .stoppedThere)
        #expect(harness.heldUp?.isLasting == true)
        #expect(harness.heldUp?.isEverythingElseSaved == true)
    }

    /// "Stopped there" needs both answers, and nothing says which of them comes first. The second sync
    /// has nothing but the start of the newest page to show that the pendant is still there.
    @Test func aStopCountsWhicheverAnswerComesFirst() async throws {
        var faults = stopping(at: 3)
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 3, missingPages: 20)))
        faults.answersInfoLast = true
        harness.pendant.setFaults(faults)
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 0, missingPages: 20)))
        #expect(harness.heldUp?.shape == .stoppedThere)
        #expect(harness.heldUp?.syncs == 2)
    }

    /// "Each page that this iPhone holds no verified copy of." The bytes of a saved page can go bad,
    /// and then the pendant can't clear its own copy until it has sent the page again.
    @Test(arguments: [(withholding([16]), HeldUpAudio.Shape.passedOver), (stopping(at: 16), .stoppedThere)])
    func aDamagedCopyDoesNotHideAMiss(faults: SimulatedPendant.Faults, shape: HeldUpAudio.Shape) async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        #expect(Database(try #require(harness.database)).execute("UPDATE page SET body = x'00' WHERE page_index = 16"))
        harness.pendant.append(idlePages(24..<34))
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.oldestPage == 16)
        #expect(harness.heldUp?.pages == 1)
        #expect(harness.heldUp?.shape == shape)
        #expect(harness.heldUp?.syncs == 1)
        #expect(harness.pendant.storedPages.first?.index == 16)
    }

    /// "Each page that this iPhone holds no verified copy of" is also what a sync waits for, so a copy
    /// that went bad is fetched again although the pendant has recorded nothing new.
    @Test(arguments: [0, 10]) func aDamagedCopyIsFetchedAgain(newPages: Int) async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        #expect(Database(try #require(harness.database)).execute("UPDATE page SET body = x'00' WHERE page_index = 16"))
        harness.pendant.append(idlePages(24..<24 + newPages))
        harness.pendant.setFaults(withholding([16]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.oldestPage == 16)

        harness.pendant.setFaults(.init())
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp == nil)
        #expect(try await harness.store.provenPageIndexes(from: source).contains(16))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15 + newPages...23 + newPages))
        try harness.expectNothingLost()
    }

    // MARK: What never counts

    /// "Stopped there: the download ended at the page." One that never began ended nowhere, and a
    /// pendant that no longer answers can be gone.
    @Test(arguments: [true, false]) func aDownloadThatBringsNothingIsNotCounted(isAnswering: Bool) async throws {
        var faults = stopping(at: 0)
        if isAnswering { faults.stallBeforePage = 0 }
        // The pendant has to go quiet before the app asks why no pages come.
        let harness = try Harness(twoConversations(), faults: faults, timeout: .seconds(1))
        await harness.session.connect()
        try await harness.downloadBegins()
        if !isAnswering { faults.unansweredRequests = [.info, .status] }
        harness.pendant.setFaults(faults)
        #expect(await harness.outcome {} == .failed("The pendant stopped responding. Try syncing again."))
        #expect(harness.heldUp == nil)
        #expect(try harness.notes() == 23)
        #expect(try harness.notes("kind <> 0") == 0)
    }

    /// "A lost fragment is never counted." Page 20 is the last one sent here, so losing part of it
    /// looks like a pendant that stopped there.
    @Test(arguments: [3, 20]) func aLostFragmentIsNeverCounted(page: Int) async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [page]
        let harness = try Harness(twoConversations().dropLast(2), faults: faults)
        for _ in 0..<3 {
            guard case .finished(let summary) = await harness.reconnect(hoursLater: 1) else {
                Issue.record("expected the sync to finish")
                return
            }
            #expect(summary.missingPages == 1)
            #expect(harness.heldUp == nil)
        }
        #expect(try harness.notes("kind = 0") == 1)
        #expect(try harness.notes() == 1)
    }

    /// "No message in the download failed to decode or lacked a fragment", whichever page it was.
    @Test func aLostFragmentElsewhereLeavesTheWholeDownloadUnclear() async throws {
        var faults = withholding([3])
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        faults.damagedPages = [16]
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
        faults.damagedPages = []
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)
    }

    /// The same on one link, with a pendant that gives the page the same message number every time. The
    /// first sync clears pages 0 to 2, so the other two are alike. What they lost says nothing about the last.
    @Test func aFragmentLostTwiceUnderOneNumberIsNeverCounted() async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [3]
        faults.numbersMessagesAgain = true
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        for _ in 0..<2 {
            #expect(await harness.syncAgain() == .finished(SyncSummary(newPages: 0, missingPages: 1)))
            #expect(harness.heldUp == nil)
        }
        harness.pendant.setFaults(withholding([3]))
        _ = await harness.syncAgain()
        #expect(harness.heldUp?.syncs == 1)
    }

    /// "The session counts messages it cannot decode instead of dropping them unseen", whether it is the
    /// packet, the message, or what the message says it answers.
    @Test(arguments: [
        Data([0xff]), PendantPacket(messageIndex: 9_999, sequence: 0, count: 1, payload: Data([0xff])).encoded(),
        batteryUpdate { $0.bytes(6, Data([0xff])) },
        batteryUpdate { $0.message(6) { $0.varint(1, 900); $0.bytes(2, Data([0xff])) } },
    ])
    func aMessageThatCannotBeDecodedLeavesTheWholeDownloadUnclear(message: Data) async throws {
        let pendant = SimulatedPendant(pages: twoConversations(), faults: withholding([3]))
        let store = try PageStore(url: nil)
        let transport = GarbledTransport(pendant, message: message, after: 10)
        let session = PendantSession(
            transport: transport, store: store, replyTimeout: .milliseconds(300), quietTimeout: .milliseconds(300)
        )
        let running = Task { await session.run() }
        defer { running.cancel() }
        await session.connect()
        for await snapshot in session.snapshots {
            guard case .finished(let summary) = snapshot.sync else { continue }
            #expect(summary == SyncSummary(newPages: 22, missingPages: 1))
            #expect(snapshot.heldUp == nil)
            break
        }
    }

    /// "Unclear: a dropped connection or a cancelled sync."
    @Test func aSyncThatIsCutShortIsNotCounted() async throws {
        var faults = withholding([3])
        faults.disconnectBeforePage = 10
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected the dropped link to fail the sync")
            return
        }
        #expect(try harness.notes() == 14)
        #expect(try harness.notes("kind <> 0") == 0)

        faults = withholding([3])
        faults.stallBeforePage = 12
        let cancelled = try Harness(twoConversations(), faults: faults, timeout: .seconds(40))
        await cancelled.session.connect()
        try await cancelled.downloadBegins()
        await cancelled.session.disconnect()
        #expect(try cancelled.notes("page_index = 3") == 1)
        #expect(try cancelled.notes("kind <> 0") == 0)
    }

    enum Change: CaseIterable { case silent, erased }

    /// "The pendant answered the app's next status request with the same oldest page."
    @Test(arguments: Change.allCases) func aPendantThatIsGoneOrErasedDidNotStopAtAPage(change: Change) async throws {
        var faults = stopping(at: 3)
        faults.sendsStoppedPage = .afterDownload
        // The change has to come before the app asks why no more pages come.
        let harness = try Harness(twoConversations(), faults: faults, timeout: .seconds(1))
        await harness.session.connect()
        try await harness.downloadBegins()
        switch change {
        case .silent:
            faults.unansweredRequests = [.info, .status]
            faults.sendsStoppedPage = nil
            harness.pendant.setFaults(faults)
        case .erased:
            harness.pendant.wipe(leaving: idlePages(0..<24))
        }
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 3, missingPages: 20)))
        #expect(harness.heldUp == nil)
        #expect(try harness.notes("kind <> 0") == 0)
        #expect(try harness.notes() == 20)

        // By the next answers page 3 of the erased pendant has come, which is not the one missing here.
        _ = await harness.syncAgain()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...2))
    }

    /// "This iPhone holds a verified copy" only of what came over the link it asked on.
    @Test func aPageThatComesAfterItsLinkIsNotSaved() async throws {
        let harness = try Harness(twoConversations(), faults: stopping(at: 3))
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.heldUp?.syncs == 1)
        _ = await harness.syncWhenReady {
            harness.pendant.dropLink()
            harness.pendant.sendStoppedPage()
            harness.pendant.start()
        }
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...2))
        #expect(harness.heldUp?.syncs == 2)
    }

    /// "At least 2 connections, so one bad link cannot count three times." iOS can end the app and
    /// open it again without the link ever going down.
    @Test func aLinkHandedBackIsNotAnotherConnection() async throws {
        let first = try Harness(twoConversations(), faults: withholding([3]))
        _ = await first.outcome { await first.session.connect() }
        first.clock.advance(hours: 1)

        let harness = try await first.relaunched(restoringLink: true)
        harness.pendant.setFaults(withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.heldUp?.syncs == 2)
        #expect(harness.heldUp?.connections == 1)
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 3)
        #expect(harness.heldUp?.connections == 2)
    }

    /// The same for a link that stays up and that the app sets up again after a write failed.
    @Test func aLinkThatIsSetUpAgainIsNotAnotherConnection() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        for _ in 0..<2 {
            harness.clock.advance(hours: 13)
            _ = await harness.syncWhenReady { harness.pendant.startOver() }
        }
        #expect(harness.heldUp?.syncs == 3)
        #expect(harness.heldUp?.connections == 1)
        #expect(harness.heldUp?.isLasting == false)

        harness.clock.advance(hours: 1)
        _ = await harness.syncWhenReady {
            harness.pendant.dropLink()
            harness.pendant.start()
        }
        #expect(harness.heldUp?.syncs == 4)
        #expect(harness.heldUp?.connections == 2)
        #expect(harness.heldUp?.isLasting == true)
    }

    /// "At least 24 hours between the first and the last", in the order they happened. A clock that was
    /// a day ahead for one sync and is put right makes no day.
    @Test func aClockThatIsSetBackMakesNoDay() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 25)
        _ = await harness.reconnect(hoursLater: -24.5)
        #expect(harness.heldUp?.syncs == 3)
        #expect(harness.heldUp?.connections == 3)
        #expect(harness.heldUp?.firstMissedAt == start)
        #expect(harness.heldUp?.lastMissedAt == start.addingTimeInterval(1800))
        #expect(harness.heldUp?.isLasting == false)
    }

    /// "Unclear" leaves what earlier syncs showed as it was. This one ends before page 5 with a broken
    /// message, which is neither passing page 3 over nor stopping at it.
    @Test func anUnclearSyncDoesNotTurnAPageThatWasPassedOverIntoAStop() async throws {
        var faults = withholding([3])
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        faults.damagedPages = [4]
        faults.stopsAtPage = 5
        harness.pendant.setFaults(faults)
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 0, missingPages: 1)))
        #expect(harness.heldUp?.syncs == 1)
        #expect(harness.heldUp?.shape == .passedOver)
    }

    /// A report that makes no sense must not fill the phone. A pendant has room for 95,232 pages.
    @Test(arguments: [(95_231, 1), (1_000_000, nil)] as [(Int, Int?)])
    func aPendantThatSaysItHoldsFarTooMuchIsNotBelieved(newest: Int, syncs: Int?) async throws {
        let pages = twoConversations().dropLast() + [SimulatedPendant.telemetryPage(newest, at: start.addingTimeInterval(4000))]
        let harness = try Harness(Array(pages), faults: withholding([3]))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 22, missingPages: newest - 22)))
        #expect(harness.heldUp?.syncs == syncs)
        #expect(try harness.notes() == (syncs == nil ? 0 : newest - 22))
    }

    // MARK: Starting over

    /// "A page that later arrives and is verified deletes its records."
    @Test func aPageThatArrivesIsForgottenAndClearedTheNormalWay() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.freeingRequests == [2])

        harness.pendant.setFaults(.init())
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(harness.heldUp == nil)
        #expect(try harness.notes() == 0)
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    /// "An arrival resets the count." An empty page has to arrive twice before it is proven, so it
    /// can be withheld again after it arrived.
    @Test func anArrivalResetsTheCount() async throws {
        var pages = twoConversations()
        pages[3] = SimulatedPendant.Page(index: 3, body: Data())
        let harness = try Harness(pages, faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)

        harness.pendant.setFaults(.init())
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp == nil)

        harness.pendant.setFaults(withholding([3]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
    }

    /// "No arrival in between" holds on a phone too full to note anything, whether the page that
    /// arrived could be saved without a note or could not even be saved.
    @Test(arguments: [["INSERT ON missed_page", "DELETE ON missed_page"], ["INSERT ON page"]])
    func anArrivalResetsTheCountOnAFullPhone(refused: [String]) async throws {
        var pages = twoConversations()
        pages[3] = SimulatedPendant.Page(index: 3, body: Data())
        let harness = try Harness(pages, faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)

        let database = Database(try #require(harness.database))
        for (number, action) in refused.enumerated() {
            #expect(database.execute("CREATE TRIGGER full_\(number) BEFORE \(action) BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        harness.pendant.setFaults(.init())
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp == nil)
        for number in refused.indices { #expect(database.execute("DROP TRIGGER full_\(number)")) }

        harness.pendant.setFaults(withholding([3]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
    }

    /// The same for a page that comes when the sync no longer waits for it: while the pendant is asked
    /// what it may clear, or once the sync is over.
    @Test(arguments: [SimulatedPendant.Moment.freeing, .afterDownload])
    func aPageThatComesLateResetsTheCount(moment: SimulatedPendant.Moment) async throws {
        var pages = twoConversations(), faults = stopping(at: 3)
        pages[3] = SimulatedPendant.Page(index: 3, body: Data())
        faults.sendsStoppedPage = moment
        let harness = try Harness(pages, faults: faults)
        await harness.session.connect()
        await harness.outcome(.finished(SyncSummary(newPages: 4, missingPages: 19)))
        #expect(harness.heldUp == nil)
        #expect(harness.pendant.storedPages.first?.index == 3)
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...3))

        harness.pendant.setFaults(stopping(at: 3))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.shape == .stoppedThere)
        #expect(harness.heldUp?.syncs == 1)
        try harness.expectNothingLost()
    }

    /// The same for one that comes while the store is still at work on what the sync missed.
    @Test func aPageThatComesWhileItsSyncIsNotedResetsTheCount() async throws {
        var pages = twoConversations(), faults = stopping(at: 3)
        pages[3] = SimulatedPendant.Page(index: 3, body: Data())
        let harness = try Harness(pages, faults: faults), store = harness.store
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.heldUp?.syncs == 1)

        let asked = harness.downloads
        await harness.session.disconnect()
        await harness.session.connect()
        try await harness.downloadBegins(after: asked)
        faults.unansweredRequests = [.info, .status]
        harness.pendant.setFaults(faults)
        let isFree = await store.keepBusy()
        // The sync gives up after two silences of 0.3 seconds, and then needs the store. On a slower
        // computer the page comes before that, which has to end the same way.
        try? await Task.sleep(for: .seconds(1.5))
        harness.pendant.sendStoppedPage()
        try? await Task.sleep(for: .milliseconds(100))
        isFree.signal()
        for _ in 0..<200 where try await !store.savedPageIndexes(from: source).contains(3) {
            try await Task.sleep(for: .milliseconds(5))
        }

        harness.pendant.setFaults(stopping(at: 3))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
    }

    /// "A page that later arrives and is verified deletes its records", and what the app says goes with
    /// them, although no other sync ran.
    @Test func aPageThatComesAfterItsSyncCorrectsWhatThatSyncSaid() async throws {
        var faults = stopping(at: 22)
        faults.sendsStoppedPage = .afterDownload
        let store = try PageStore(url: nil), history = SyncHistory(url: nil)
        let session = PendantSession(
            transport: SimulatedPendant(pages: twoConversations(), faults: faults), store: store,
            replyTimeout: .milliseconds(300), quietTimeout: .milliseconds(300), history: history
        )
        let running = Task { await session.run() }
        defer { running.cancel() }
        await session.connect()
        for await snapshot in session.snapshots {
            guard case .finished(let summary) = snapshot.sync, summary.missingPages == 0 else { continue }
            #expect(summary.newPages == 23)
            #expect(snapshot.pagesSavedLate == 1)
            #expect(snapshot.heldUp == nil)
            #expect(snapshot.alert == nil)
            break
        }
        #expect(try await store.provenPageIndexes(from: source) == IndexSet(0...22))
        let record = try #require(history.records.first)
        #expect(record.ending == .finished(missingPages: 0))
        #expect(record.pagesCopied == 23)
        #expect(record.heldUp == nil)
    }

    /// The same when such a page can't be saved, whatever else about it can't be written, and also when
    /// the app is closed right after, as long as one write went through. "Each page" is counted for
    /// itself, so page 3, which never came, keeps its count.
    @Test(arguments: [
        ([], false), ([], true),
        (["DELETE ON missed_page WHEN old.page_index = 7 AND old.kind <> 0"], false),
        (["DELETE ON missed_page WHEN old.page_index = 7 AND old.kind <> 0"], true),
        (["DELETE ON missed_page WHEN old.page_index = 7 AND old.kind <> 0", "INSERT ON unnoted_arrival WHEN new.page_index = 7"], false),
    ])
    func aLatePageThatCannotBeSavedResetsTheCount(refusedToo: [String], isClosed: Bool) async throws {
        var faults = stopping(at: 7)
        faults.withheldPages = [3]
        let untilNow = faults
        var harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)

        let database = Database(try #require(harness.database))
        let refused = ["INSERT ON page WHEN new.page_index = 7"] + refusedToo
        for (number, action) in refused.enumerated() {
            #expect(database.execute("CREATE TRIGGER full_\(number) BEFORE \(action) BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        faults.sendsStoppedPage = .afterDownload
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        await harness.outcome(.failed("Could not save recordings: full"))
        #expect(harness.heldUp == nil)
        for number in refused.indices { #expect(database.execute("DROP TRIGGER full_\(number)")) }

        if isClosed { harness = try await harness.relaunched() }
        harness.pendant.setFaults(untilNow)
        for syncs in 1...2 {
            _ = await harness.reconnect(hoursLater: 1)
            #expect(try harness.notes("page_index = 7 AND kind <> 0") == syncs)
            #expect(harness.heldUp?.oldestPage == 3)
            #expect(harness.heldUp?.syncs == 3 + syncs)
        }
    }

    /// A late page is saved, and the app hears of it, when only the notes about missed pages can't be
    /// changed, or not even be read.
    @Test(arguments: [
        "CREATE TRIGGER full BEFORE DELETE ON missed_page WHEN old.kind <> 0 BEGIN SELECT RAISE(ABORT, 'full'); END",
        "DROP TABLE missed_page",
    ])
    func aLatePageIsSavedWhateverHappensToTheNotes(damage: String) async throws {
        var faults = stopping(at: 22)
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.heldUp?.syncs == 1)

        #expect(Database(try #require(harness.database)).execute(damage))
        faults.sendsStoppedPage = .afterDownload
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        await harness.outcome(.finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(harness.lastSnapshot.pagesSavedLate == 1)
        #expect(harness.heldUp == nil)
        #expect(try await harness.store.provenPageIndexes(from: source).contains(22))
    }

    /// "No arrival in between" holds when neither the page nor any note about its sync could be written,
    /// and when the app was closed right after.
    @Test(arguments: [false, true]) func anArrivalThatLeftNoTraceResetsTheCount(isClosed: Bool) async throws {
        var harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)

        let database = Database(try #require(harness.database))
        let refused = ["INSERT ON page", "DELETE ON unnoted_arrival"]
        for (number, action) in refused.enumerated() {
            #expect(database.execute("CREATE TRIGGER full_\(number) BEFORE \(action) BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        harness.pendant.setFaults(.init())
        #expect(await harness.reconnect(hoursLater: 1) == .failed("Could not save recordings: full"))
        #expect(try await !harness.store.savedPageIndexes(from: source).contains(3))
        #expect(try harness.notes("page_index = 3") == 2)
        for number in refused.indices { #expect(database.execute("DROP TRIGGER full_\(number)")) }

        if isClosed { harness = try await harness.relaunched() }
        harness.pendant.setFaults(withholding([3]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
    }

    // MARK: What a skip may count

    /// "Skip never relies on a count that an arrival may have ended: if a page comes after its sync,
    /// nothing about it can be written, and the app closes before the next sync, the misses before it
    /// don't count toward Skip after the restart, while the notice keeps its count when iOS closes the
    /// app in the ordinary way." Both leave the same on the drive. Page 3 comes in neither.
    @Test(arguments: [true, false]) func aSkipStartsOverWhenTheAppDoes(isPageLost: Bool) async throws {
        var faults = stopping(at: 7)
        faults.withheldPages = [3]
        var harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 25)
        #expect(try await harness.forSkip(3)?.syncs == 2)
        #expect(try await harness.forSkip(7)?.syncs == 2)
        if isPageLost {
            try await harness.losesALatePage()
            #expect(try await harness.forSkip(3)?.syncs == 2)
            #expect(try await harness.forSkip(7) == nil)
        }

        harness = try await harness.relaunched()
        #expect(try await harness.forSkip() == nil)
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect(hoursLater: 1)
        let again = start.addingTimeInterval(26 * 3600)
        #expect(try await harness.forSkip() == HeldUpAudio(
            oldestPage: 3, pages: 2, shape: .passedOver, syncs: 1, connections: 1,
            firstMissedAt: again, lastMissedAt: again, isEverythingElseSaved: false
        ))
        // Page 7 is the one that was lost.
        #expect(try await harness.forSkip(7) == HeldUpAudio(
            oldestPage: 7, pages: 1, shape: .stoppedThere, syncs: 1, connections: 1,
            firstMissedAt: again, lastMissedAt: again, isEverythingElseSaved: true
        ))
        if !isPageLost {
            #expect(harness.heldUp?.syncs == 3)
            #expect(harness.heldUp?.firstMissedAt == start)
            #expect(harness.heldUp?.isLasting == true)
        }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip()?.syncs == 2)
    }

    /// "Clean misses in at least 3 syncs on at least 2 connections, 24 hours or more from first to last, no
    /// arrival between": while the app keeps running a skip counts what the notice counts, until a page
    /// comes that leaves nothing on the drive.
    @Test func aSkipCountsWhatTheNoticeCountsUntilAPageIsLost() async throws {
        let harness = try Harness(twoConversations(), faults: stopping(at: 3))
        _ = await harness.outcome { await harness.session.connect() }
        for _ in 0..<2 { _ = await harness.reconnect(hoursLater: 12) }
        #expect(harness.heldUp?.isLasting == true)
        #expect(try await harness.forSkip() == harness.heldUp)

        try await harness.losesALatePage()
        #expect(try await harness.forSkip() == nil)
        for syncs in 1...2 {
            _ = await harness.reconnect(hoursLater: 12)
            #expect(try await harness.forSkip()?.syncs == syncs)
        }
    }

    /// "No arrival between" is each page's own: when only a mark says that one came late, it counts for
    /// nothing from then on, and page 3 keeps its count.
    @Test func aSkipCountsNothingOfAPageThatIsOnlyMarked() async throws {
        var faults = stopping(at: 7)
        faults.withheldPages = [3]
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.forSkip()?.pages == 2)

        let database = Database(try #require(harness.database))
        for (number, action) in ["INSERT ON page", "DELETE ON missed_page"].enumerated() {
            #expect(database.execute("CREATE TRIGGER full_\(number) BEFORE \(action) BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        harness.pendant.sendStoppedPage()
        await harness.outcome(.failed("Could not save recordings: full"))
        #expect(try await harness.forSkip()?.pages == 1)
        #expect(try await harness.forSkip()?.oldestPage == 3)
    }

    /// The same for a page that comes while the store is still at work on what the sync missed, and whose
    /// audio is refused just as the link ends.
    @Test func aSkipStartsOverWhenAPageIsLostWhileItsSyncIsNoted() async throws {
        var faults = stopping(at: 3)
        let harness = try Harness(twoConversations(), faults: faults), store = harness.store
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.forSkip()?.syncs == 1)

        let asked = harness.downloads
        await harness.session.disconnect()
        await harness.session.connect()
        try await harness.downloadBegins(after: asked)
        faults.unansweredRequests = [.info, .status]
        harness.pendant.setFaults(faults)
        let database = Database(try #require(harness.database))
        let refused = [
            "INSERT ON page WHEN new.page_index = 3", "DELETE ON missed_page WHEN old.kind <> 0",
            "INSERT ON unnoted_arrival WHEN new.page_index = 3",
        ]
        for (number, action) in refused.enumerated() {
            #expect(database.execute("CREATE TRIGGER full_\(number) BEFORE \(action) BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        let isFree = await store.keepBusy()
        // As in `aPageThatComesWhileItsSyncIsNotedResetsTheCount`: by then the sync needs the store.
        try? await Task.sleep(for: .seconds(1.5))
        harness.pendant.sendStoppedPage()
        await harness.loseLink()
        isFree.signal()
        for _ in 0..<200 where try await harness.forSkip() != nil { try await Task.sleep(for: .milliseconds(5)) }

        for number in refused.indices { #expect(database.execute("DROP TRIGGER full_\(number)")) }
        harness.pendant.setFaults(stopping(at: 3))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip()?.syncs == 1)
        #expect(harness.heldUp?.syncs == 1)
    }

    /// The same when a skip asks while the store is busy, and the page comes before it gets an answer:
    /// after its sync, or while the store has yet to note what the sync missed.
    @Test(arguments: [true, false]) func aSkipThatWaitsForTheStoreKnowsOfAPageThatCameMeanwhile(isSyncOver: Bool) async throws {
        var faults = withholding([3, 7])
        let harness = try Harness(twoConversations(), faults: faults), store = harness.store
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.forSkip()?.pages == 2)

        if !isSyncOver {
            let asked = harness.downloads
            await harness.session.disconnect()
            await harness.session.connect()
            try await harness.downloadBegins(after: asked)
            faults.unansweredRequests = [.info, .status]
            harness.pendant.setFaults(faults)
            // Once everything else is saved the app asks what it can clear. It waits 0.3 seconds for an
            // answer, and then needs the store for what was missed.
            let questions = harness.questions
            while harness.questions == questions { try await Task.sleep(for: .milliseconds(5)) }
        }
        let isFree = await store.keepBusy()
        try? await Task.sleep(for: .seconds(1))
        let answer = Task { try await store.heldUpAudioForSkip(offered: 3..<4, from: source) }
        try? await Task.sleep(for: .milliseconds(100))
        harness.pendant.setFaults(stopping(at: 3))
        harness.pendant.sendStoppedPage()
        try? await Task.sleep(for: .milliseconds(100))
        isFree.signal()
        #expect(try await answer.value == nil)
        let syncs = isSyncOver ? 1 : 2
        for _ in 0..<200 where try await harness.forSkip(7)?.syncs != syncs { try await Task.sleep(for: .milliseconds(5)) }
        #expect(try await harness.forSkip()?.oldestPage == 7)
        #expect(try await harness.forSkip()?.syncs == syncs)
    }

    /// The same for a page that was in the app but not read yet when the person disconnected.
    @Test func aSkipStartsOverWhenThePageIsReadAfterAStop() async throws {
        var faults = stopping(at: 7)
        faults.withheldPages = [3]
        let harness = try Harness(twoConversations(), faults: faults), pendant = harness.pendant
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip(7)?.syncs == 2)

        await harness.session.disconnect { pendant.sendStoppedPage() }
        for _ in 0..<200 where try await harness.forSkip(7) != nil { try await Task.sleep(for: .milliseconds(5)) }
        #expect(try await harness.forSkip(7) == nil)
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip(7)?.syncs == 1)
        #expect(try await harness.forSkip(3)?.syncs == 3)
        #expect(harness.heldUp?.syncs == 3)
    }

    /// The same for a page that the app turns away, because it comes over a link on which the pendant
    /// hasn't said yet which one it is. Any other page ends no count.
    @Test(arguments: [7, 5]) func aSkipStartsOverWhenThePageIsTurnedAway(page: Int) async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3, 7]))
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.forSkip()?.pages == 2)

        // The link is set up again, and the pendant answers nothing but sends the page.
        var faults = stopping(at: page)
        faults.unansweredRequests = [.info, .status]
        harness.pendant.setFaults(faults)
        _ = await harness.syncWhenReady {
            harness.pendant.startOver()
            harness.pendant.sendStoppedPage()
        }
        #expect(try await harness.forSkip(3)?.syncs == 1)
        #expect(try await harness.forSkip(7)?.syncs == (page == 7 ? nil : 1))

        harness.pendant.setFaults(withholding([3, 7]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip(3)?.syncs == 2)
        #expect(try await harness.forSkip(7)?.syncs == (page == 7 ? 1 : 2))
        #expect(harness.heldUp?.syncs == 2)
    }

    /// A page is one pendant's own: the same number from another ends its count only when nothing says
    /// which of them sent it.
    @Test func aSkipKeepsItsCountWhenAnotherPendantSendsAPage() async throws {
        let store = try PageStore(url: nil)
        let sources = [source, PageStore.Source(deviceID: source.deviceID + 1, storageInstance: source.storageInstance)]
        for source in sources {
            _ = try await store.noteMisses(of: DownloadReport(
                offered: 3..<5, arrived: [4], stoppedAt: nil, isConclusive: true, lostArrivals: [],
                arrivals: store.arrivalCount, connection: 1, endedAt: start
            ), from: source)
        }
        store.pageCame(3, from: sources[0])
        #expect(try await store.heldUpAudioForSkip(offered: 3..<4, from: sources[0]) == nil)
        #expect(try await store.heldUpAudioForSkip(offered: 3..<4, from: sources[1])?.syncs == 1)
        store.pageCame(3, from: nil)
        #expect(try await store.heldUpAudioForSkip(offered: 3..<4, from: sources[1]) == nil)
    }

    /// While a download runs a page can have arrived that is nowhere but in memory.
    @Test func aSkipCountsNothingWhileADownloadRuns() async throws {
        var faults = withholding([3])
        let harness = try Harness(twoConversations(), faults: faults, timeout: .seconds(1))
        _ = await harness.outcome { await harness.session.connect() }
        #expect(try await harness.forSkip()?.syncs == 1)

        faults.stallBeforePage = 12
        harness.pendant.setFaults(faults)
        let asked = harness.downloads
        await harness.session.disconnect()
        await harness.session.connect()
        try await harness.downloadBegins(after: asked)
        #expect(try await harness.forSkip() == nil)
    }

    /// Each page has a count of its own, also one that is held up only after the others have come and the
    /// notes about them, some from before the app was closed, are gone.
    @Test func aSkipCountsAPageThatIsHeldUpAfterTheOthersCame() async throws {
        var harness = try Harness(twoConversations(), faults: withholding([3, 7]))
        _ = await harness.outcome { await harness.session.connect() }
        harness = try await harness.relaunched()
        harness.pendant.setFaults(withholding([3, 7]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip()?.syncs == 1)
        harness.pendant.setFaults(.init())
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try harness.notes() == 0)

        harness.pendant.append(idlePages(24..<34))
        harness.pendant.setFaults(withholding([24]))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(try await harness.forSkip()?.oldestPage == 24)
        #expect(try await harness.forSkip()?.syncs == 1)
    }

    /// When nothing can be written before the pendant is asked for pages, it isn't asked. No page came,
    /// so what was counted still stands.
    @Test func aPhoneThatCanSaveNothingAsksForNothing() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        let downloads = harness.downloads
        let database = Database(try #require(harness.database))
        #expect(database.execute("BEGIN IMMEDIATE"))
        guard case .failed = await harness.reconnect(hoursLater: 1) else {
            Issue.record("expected the sync to fail")
            return
        }
        #expect(harness.downloads == downloads)
        #expect(database.execute("ROLLBACK"))
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)
    }

    /// "An erased pendant starts from zero."
    @Test func anErasedPendantStartsFromZero() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 2)

        await harness.session.disconnect()
        harness.pendant.wipe(leaving: twoConversations())
        _ = await harness.reconnect(hoursLater: 1)
        #expect(harness.heldUp?.syncs == 1)
        #expect(harness.heldUp?.connections == 1)
    }

    // MARK: Clearing and saving stay as they were

    /// "This part never clears anything new", however long a page is held up.
    @Test(arguments: [withholding([3]), stopping(at: 3)])
    func nothingIsClearedPastAPageThatIsHeldUp(faults: SimulatedPendant.Faults) async throws {
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        for round in 0..<4 {
            harness.pendant.append(idlePages(24 + round * 20..<44 + round * 20))
            _ = await harness.reconnect(hoursLater: 24)
        }
        #expect(harness.heldUp?.isLasting == true)
        #expect(harness.heldUp?.syncs == 5)
        #expect(harness.freeingRequests == [2])
        #expect(harness.pendant.storedPages.map(\.index) == Array(3...103))
        try harness.expectNothingLost()
    }

    /// Everything the plan leaves alone still holds with the two new faults among the old ones, in
    /// any order: what is cleared is on disk, and once the faults end nothing is left to say.
    @Test(arguments: 0..<16) func losesNothingWhateverIsHeldUp(seed: UInt64) async throws {
        var random = Seeded(state: seed)
        var harness = try Harness(idlePages(0..<60), timeout: .milliseconds(100))
        for round in 0..<5 {
            let held = harness.pendant.storedPages.map(\.index)
            var faults = SimulatedPendant.Faults()
            faults.withheldPages = Set(held.filter { _ in Int.random(in: 0..<15, using: &random) == 0 })
            if Bool.random(using: &random) { faults.stopsAtPage = held.randomElement(using: &random) }
            faults.sendsStoppedPage = [nil, .freeing, .afterDownload].randomElement(using: &random)!
            if Bool.random(using: &random) { faults.damagedPages = Set(held.filter { _ in Int.random(in: 0..<30, using: &random) == 0 }) }
            if Int.random(in: 0..<4, using: &random) == 0 { faults.disconnectBeforePage = held.randomElement(using: &random) }
            harness.pendant.setFaults(faults)
            _ = await harness.reconnect(hoursLater: 1)
            try harness.expectNothingLost()
            #expect(harness.heldUp?.syncs ?? 0 <= round + 1)
            if Bool.random(using: &random) { harness = try await harness.relaunched() }
            harness.pendant.append(idlePages(60 + round * 10..<70 + round * 10))
        }
        harness.pendant.setFaults(.init())
        for _ in 0..<5 where harness.pendant.storedPages.count > 9 { _ = await harness.reconnect(hoursLater: 1) }
        #expect(harness.pendant.storedPages.count == 9)
        #expect(harness.heldUp == nil)
        #expect(try harness.notes() == 0)
        try harness.expectNothingLost()
    }

    /// "Recordings keep being copied either way", also on a phone that can't keep these notes.
    @Test func aPhoneThatCannotNoteAMissStillSavesPages() async throws {
        let harness = try Harness(twoConversations(), faults: withholding([3]))
        _ = await harness.outcome { await harness.session.connect() }
        let database = Database(try #require(harness.database))
        for action in ["INSERT", "DELETE"] {
            #expect(database.execute("CREATE TRIGGER no_\(action) BEFORE \(action) ON missed_page BEGIN SELECT RAISE(ABORT, 'full'); END"))
        }
        harness.pendant.setFaults(.init())
        #expect(await harness.reconnect(hoursLater: 1) == .finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(harness.heldUp == nil)
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    // MARK: Sync history

    /// "Sync history says how much audio is held up, in how many syncs", also after the app was closed.
    @Test func theHistoryKeepsWhatEachSyncFound() async throws {
        let folder = Folder()
        let file = folder.url.appending(path: "sync-history.json")
        let history = SyncHistory(url: file)
        let session = PendantSession(
            transport: SimulatedPendant(pages: twoConversations(), faults: withholding([3])),
            store: try PageStore(url: folder.database), replyTimeout: .milliseconds(300), quietTimeout: .milliseconds(300),
            history: history, now: { start }
        )
        let running = Task { await session.run() }
        defer { running.cancel() }
        await session.connect()
        for await records in history.changes where records.first?.ending != nil { break }
        #expect(SyncHistory(url: file).records.map(\.heldUp) == [HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .passedOver, syncs: 1, connections: 1,
            firstMissedAt: start, lastMissedAt: start, isEverythingElseSaved: true
        )])
    }

    /// The version before this one wrote no such field, and its history has to stay.
    @Test func aHistoryFromTheVersionBeforeIsKept() throws {
        let folder = Folder()
        try FileManager.default.createDirectory(at: folder.url, withIntermediateDirectories: true)
        let file = folder.url.appending(path: "sync-history.json")
        try Data("""
            [{"id":"5B1C6B0E-6B0B-4F0A-9C39-0B1E4A6D7F10","startedAt":788000000,"endedAt":788000012,"trigger":"pendantUpdate",\
            "inBackground":true,"pagesCopied":22,"pagesFreed":3,"ending":{"finished":{"missingPages":1}}}]
            """.utf8).write(to: file)
        let record = try #require(SyncHistory(url: file).records.first)
        #expect(record.pagesCopied == 22)
        #expect(record.ending == .finished(missingPages: 1))
        #expect(record.heldUp == nil)
    }
}

/// Hands on what a pendant says, and once, after some of it, bytes that mean nothing.
private struct GarbledTransport: PendantTransport {
    let events: AsyncStream<TransportEvent>
    private let pendant: SimulatedPendant

    init(_ pendant: SimulatedPendant, message: Data, after count: Int) {
        self.pendant = pendant
        let (events, continuation) = AsyncStream<TransportEvent>.makeStream()
        self.events = events
        let forwarding = Task {
            var heard = 0
            for await event in pendant.events {
                continuation.yield(event)
                guard case .received = event else { continue }
                heard += 1
                if heard == count { continuation.yield(.received(message)) }
            }
        }
        continuation.onTermination = { _ in forwarding.cancel() }
    }

    func start() { pendant.start() }
    func stop() { pendant.stop() }
    func send(_ data: Data) { pendant.send(data) }
}

/// SplitMix64, so a failing seed fails again.
private struct Seeded: RandomNumberGenerator {
    var state: UInt64

    mutating func next() -> UInt64 {
        state &+= 0x9e37_79b9_7f4a_7c15
        var value = state
        value = (value ^ (value >> 30)) &* 0xbf58_476d_1ce4_e5b9
        value = (value ^ (value >> 27)) &* 0x94d0_49bb_1331_11eb
        return value ^ (value >> 31)
    }
}
