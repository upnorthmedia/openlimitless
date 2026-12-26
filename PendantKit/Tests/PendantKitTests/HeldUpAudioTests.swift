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

    // MARK: What never counts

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

    /// "The session counts messages it cannot decode instead of dropping them unseen."
    @Test(arguments: [
        Data([0xff]), PendantPacket(messageIndex: 9_999, sequence: 0, count: 1, payload: Data([0xff])).encoded(),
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
        let harness = try Harness(twoConversations(), faults: faults)
        await harness.session.connect()
        try await harness.downloadBegins()
        switch change {
        case .silent:
            faults.unansweredRequests = [.info, .status]
            harness.pendant.setFaults(faults)
        case .erased:
            harness.pendant.wipe(leaving: twoConversations())
        }
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 3, missingPages: 20)))
        #expect(harness.heldUp == nil)
        #expect(try harness.notes("kind <> 0") == 0)
        #expect(try harness.notes() == 20)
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
        Task {
            var heard = 0
            for await event in pendant.events {
                continuation.yield(event)
                guard case .received = event else { continue }
                heard += 1
                if heard == count { continuation.yield(.received(message)) }
            }
        }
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
