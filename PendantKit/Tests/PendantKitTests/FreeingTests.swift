import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

private func idlePages(_ indexes: Range<Int>) -> [SimulatedPendant.Page] {
    indexes.map { SimulatedPendant.telemetryPage($0, at: start.addingTimeInterval(Double($0) * 60)) }
}

/// An earlier version could save a copy of a page the pendant was still writing.
private func unfinished(_ page: SimulatedPendant.Page) -> StoredPage {
    StoredPage(session: 1, run: 1, index: page.index, body: Data(page.body.prefix(7)))
}

/// The pendant holds the only other copy of a recording, so these tests check what it was
/// told to free against what is saved on disk.
@Suite(.timeLimit(.minutes(1))) struct FreeingTests {
    @Test func freesSavedPagesAndKeepsTheNewest() async throws {
        let harness = try Harness(twoConversations())
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        #expect(harness.lastSnapshot.storage?.oldestPage == 15)
        try harness.expectNothingLost()
    }

    @Test func freedAudioPlaysAfterARelaunch() async throws {
        let first = try Harness(twoConversations())
        _ = await first.outcome { await first.session.connect() }
        #expect(first.deletions.map(\.page.index) == Array(0...14))

        let harness = try await first.relaunched()
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        let recordings = try await harness.store.recordings()
        #expect(recordings.map(\.pages) == [14...22, 0...8])
        #expect(try await harness.store.opusPackets(in: try #require(recordings.last)) == SimulatedPendant.speech)
        try harness.expectNothingLost()
    }

    // MARK: Only what is saved on disk

    @Test func freesNothingWhenPagesAreOnlyInMemory() async throws {
        let harness = try Harness(twoConversations(), onDisk: false)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.freeingRequests.isEmpty)
        #expect(harness.pendant.storedPages.count == 24)
    }

    @Test func freesNothingWhenSavingFails() async throws {
        let harness = try Harness(twoConversations())
        let other = Database(try #require(harness.database))
        #expect(other.execute("BEGIN IMMEDIATE"))
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected a failed sync")
            return
        }
        #expect(harness.freeingRequests.isEmpty)

        #expect(other.execute("ROLLBACK"))
        #expect(await harness.reconnect() == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    @Test func savedCopyThatNoLongerMatchesIsNotFreedUntilItIsRepaired() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        // Page 16 is saved and still on the pendant. Damage the saved copy.
        #expect(Database(try #require(harness.database)).execute("UPDATE page SET body = x'00' WHERE page_index = 16"))
        harness.pendant.append(idlePages(24..<34))
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 16
        harness.pendant.setFaults(faults)
        await harness.session.sync()
        _ = await harness.outcome {}
        #expect(harness.pendant.storedPages.first?.index == 16)

        harness.pendant.setFaults(.init())
        _ = await harness.reconnect()
        #expect(harness.pendant.storedPages.map(\.index) == Array(25...33))
        try harness.expectNothingLost()
    }

    // MARK: Only an unbroken run of finished pages

    @Test func stopsAtAPageThatDidNotArrive() async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [3]
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 22, missingPages: 1)))
        #expect(harness.pendant.storedPages.first?.index == 3)

        harness.pendant.setFaults(.init())
        await harness.session.sync()
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 1, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    @Test func copySavedWhileThePageWasBeingWrittenIsNotEnough() async throws {
        var faults = SimulatedPendant.Faults()
        faults.damagedPages = [5]
        let harness = try Harness(twoConversations(), faults: faults)
        try await harness.store.save(twoConversations().map(unfinished), from: source)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        #expect(harness.pendant.storedPages.first?.index == 5)
        try harness.expectNothingLost()
    }

    @Test func pagesSavedByAnEarlierVersionAreFreedOnceThePendantResendsThem() async throws {
        let harness = try Harness(twoConversations())
        try await harness.store.save(twoConversations().dropLast().map(stored), from: source)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    @Test func freesDuringALongDownloadSoADroppedLinkDoesNotStartOver() async throws {
        // The pendant goes quiet at page 400. The app gives up on it only long after this test's time
        // limit, so whatever is freed here was freed while the download was still running.
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 400
        let harness = try Harness(idlePages(0..<700), faults: faults, timeout: .seconds(600))
        await harness.session.connect()
        // A busy computer takes longer, so only the suite's time limit ends these two waits.
        while harness.deletions.isEmpty { try await Task.sleep(for: .milliseconds(10)) }
        let freed = harness.deletions.map(\.page.index)
        #expect(freed.count >= 250 && freed == Array(0..<freed.count))
        try harness.expectNothingLost()

        // Freeing can begin before the last of the 400 pages has been saved.
        while try await harness.store.savedPageIndexes(from: source).count < 400 { try await Task.sleep(for: .milliseconds(10)) }
        // Disconnected first, so the pendant sends nothing more of this download once the fault is gone.
        await harness.session.disconnect()
        harness.pendant.setFaults(.init())
        #expect(await harness.reconnect() == .finished(SyncSummary(newPages: 299, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(691...699))
        try harness.expectNothingLost()
    }

    @Test func relaunchFreesWhatAnInterruptedSyncSaved() async throws {
        var faults = SimulatedPendant.Faults()
        faults.unnamedReplies = [.info, .status]
        let first = try Harness(twoConversations(), faults: faults)
        _ = await first.outcome { await first.session.connect() }
        #expect(first.pendant.storedPages.count == 24)

        let harness = try await first.relaunched()
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    // MARK: Only this pendant, as it is now

    @Test func wipedPendantIsNotFreedUsingOldPageNumbers() async throws {
        let harness = try Harness(twoConversations())
        _ = await harness.outcome { await harness.session.connect() }
        await harness.session.disconnect()
        // The same page numbers now hold different recordings, and only three arrive.
        harness.pendant.wipe(leaving: idlePages(0..<31))
        var faults = SimulatedPendant.Faults()
        faults.stallBeforePage = 3
        harness.pendant.setFaults(faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 3, missingPages: 27)))
        #expect(harness.pendant.storedPages.first?.index == 3)
        try harness.expectNothingLost()
    }

    @Test func pendantWipedWhileOutOfReachIsTreatedAsNew() async throws {
        var faults = SimulatedPendant.Faults()
        faults.disconnectBeforePage = 3
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected a failed sync")
            return
        }
        // The link comes back by itself, to a pendant whose page numbers have started again.
        harness.pendant.wipe(leaving: idlePages(0..<31))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 30, missingPages: 0)))
        #expect(try await harness.store.provenPageIndexes(from: PageStore.Source(deviceID: 0x51, storageInstance: 8)) == IndexSet(0...29))
        #expect(harness.pendant.storedPages.map(\.index) == Array(22...30))
        try harness.expectNothingLost()
    }

    /// Without the request's number, a report could be one the pendant sent earlier.
    @Test(arguments: [[.info], [.status], [.info, .status]] as [Set<SimulatedPendant.Reply>])
    func reportsThatDoNotNameTheirRequestFreeNothing(unnamed: Set<SimulatedPendant.Reply>) async throws {
        var faults = SimulatedPendant.Faults()
        faults.unnamedReplies = unnamed
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.freeingRequests.isEmpty)
        #expect(harness.pendant.storedPages.count == 24)
    }

    // MARK: Pages that cannot be read

    @Test func unreadablePagesAreFreedOnceTheyArriveTheSameTwice() async throws {
        var pages = idlePages(0..<21)
        pages[3] = SimulatedPendant.Page(index: 3, body: Data())
        pages[4] = SimulatedPendant.Page(index: 4, body: Data([0xff, 0xff, 0xff]))
        let harness = try Harness(pages)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 20, missingPages: 0)))
        #expect(harness.pendant.storedPages.first?.index == 3)

        #expect(await harness.reconnect() == .finished(SyncSummary(newPages: 0, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(12...20))
        try harness.expectNothingLost()
    }

    @Test func encryptedAudioIsFreedOnceSaved() async throws {
        let pages = (0..<21).map { SimulatedPendant.encryptedPage($0, at: start.addingTimeInterval(Double($0))) }
        let harness = try Harness(pages)
        _ = await harness.outcome { await harness.session.connect() }
        #expect(harness.pendant.storedPages.map(\.index) == Array(12...20))
        #expect(try await harness.store.recordings().first?.hasEncryptedAudio == true)
        try harness.expectNothingLost()
    }

    // MARK: Anything unexpected

    @Test func stopsForGoodWhenThePendantRefuses() async throws {
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected the sync to report a problem")
            return
        }
        #expect(harness.freeingRequests == [14])
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))

        harness.pendant.setFaults(.init())
        harness.pendant.append(idlePages(24..<40))
        #expect(await harness.reconnect() == .finished(SyncSummary(newPages: 16, missingPages: 0)))
        #expect(harness.freeingRequests == [14])
        #expect(harness.deletions.isEmpty)
    }

    @Test func stopsForGoodWhenThePendantFreesMoreThanAsked() async throws {
        var faults = SimulatedPendant.Faults()
        faults.freeing = .excessive
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected the sync to report a problem")
            return
        }
        harness.pendant.append(idlePages(24..<40))
        _ = await harness.reconnect()
        #expect(harness.freeingRequests == [14])
    }

    /// A pendant can accept a request and take a while to report the pages as gone.
    @Test func acceptedRequestIsNotRepeatedWhileConnected() async throws {
        var faults = SimulatedPendant.Faults()
        faults.freeing = .ignored
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.freeingRequests == [14])
        #expect(harness.pendant.storedPages.count == 24)

        harness.pendant.append(idlePages(24..<26))
        await harness.session.sync()
        #expect(await harness.outcome {} == .finished(SyncSummary(newPages: 2, missingPages: 0)))
        #expect(harness.freeingRequests == [14, 16])

        await harness.session.sync()
        try await Task.sleep(for: .milliseconds(200))
        #expect(harness.freeingRequests == [14, 16])
    }

    @Test func requestWithoutAnAnswerCountsOnceThePagesAreReportedGone() async throws {
        var faults = SimulatedPendant.Faults()
        faults.unnamedReplies = [.freeing]
        let harness = try Harness(twoConversations(), faults: faults)
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 23, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
    }

    @Test func stopsForGoodWhenARequestGetsNoAnswerAndNothingIsReportedGone() async throws {
        var faults = SimulatedPendant.Faults()
        faults.freeing = .ignored
        faults.unnamedReplies = [.freeing]
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected the sync to report a problem")
            return
        }
        harness.pendant.setFaults(.init())
        harness.pendant.append(idlePages(24..<40))
        _ = await harness.reconnect()
        #expect(harness.freeingRequests == [14])
    }

    @Test func lostLinkWhileFreeingLosesNothing() async throws {
        var faults = SimulatedPendant.Faults()
        faults.freeing = .disconnects
        let harness = try Harness(twoConversations(), faults: faults)
        guard case .failed = await harness.outcome({ await harness.session.connect() }) else {
            Issue.record("expected a failed sync")
            return
        }
        try harness.expectNothingLost()
        harness.pendant.append(idlePages(24..<40))
        #expect(await harness.outcome { await harness.session.connect() } == .finished(SyncSummary(newPages: 16, missingPages: 0)))
        #expect(harness.pendant.storedPages.map(\.index) == Array(31...39))
        try harness.expectNothingLost()
    }

    // MARK: Everything at once

    /// Whatever goes wrong, and in whatever order, a page the pendant freed is on disk.
    @Test(arguments: 0..<32) func neverLosesAPageWhateverGoesWrong(seed: UInt64) async throws {
        var random = SeededGenerator(seed: seed)
        let firstPage = Int.random(in: 0...70_000, using: &random)
        var nextPage = firstPage
        var made = 0
        func record(_ count: Int) -> [SimulatedPendant.Page] {
            (0..<count).map { _ in
                defer { nextPage += 1; made += 1 }
                let date = start.addingTimeInterval(Double(made) * 3)
                switch Int.random(in: 0..<12, using: &random) {
                case 0: return SimulatedPendant.Page(index: nextPage, body: Data())
                case 1: return SimulatedPendant.Page(index: nextPage, body: Data([0xff]) + withUnsafeBytes(of: made) { Data($0) })
                case 2: return SimulatedPendant.encryptedPage(nextPage, at: date)
                case 3...6: return SimulatedPendant.telemetryPage(nextPage, at: date)
                default:
                    let first = Int.random(in: 0..<500, using: &random)
                    return SimulatedPendant.audioPages(Array(SimulatedPendant.speech[first..<first + 72]), firstIndex: nextPage, startingAt: date)[0]
                }
            }
        }

        var harness = try Harness(record(.random(in: 1...320, using: &random)), timeout: .milliseconds(100))
        for page in harness.pendant.storedPages where Int.random(in: 0..<8, using: &random) == 0 {
            try await harness.store.save([unfinished(page)], from: source)
        }
        for _ in 0..<5 {
            let onPendant = harness.pendant.storedPages.map(\.index)
            var faults = SimulatedPendant.Faults()
            if Bool.random(using: &random) {
                faults.damagedPages = Set(onPendant.filter { _ in Int.random(in: 0..<20, using: &random) == 0 })
            }
            if Int.random(in: 0..<3, using: &random) == 0 { faults.disconnectBeforePage = onPendant.randomElement(using: &random) }
            if Int.random(in: 0..<4, using: &random) == 0 { faults.stallBeforePage = onPendant.randomElement(using: &random) }
            faults.freeing = [nil, nil, nil, nil, .ignored, .refused, .disconnects].randomElement(using: &random)!
            if Int.random(in: 0..<6, using: &random) == 0 {
                faults.unnamedReplies = Set(SimulatedPendant.Reply.allCases.filter { _ in Bool.random(using: &random) })
            }
            harness.pendant.setFaults(faults)

            // Something else holds the saved pages for a while, so saving fails.
            let busyAfter = Int.random(in: 0..<40, using: &random), busyFor = Int.random(in: 0..<60, using: &random)
            let url = try #require(harness.database)
            let interference = Bool.random(using: &random) ? nil : Task {
                try? await Task.sleep(for: .milliseconds(busyAfter))
                let other = Database(url)
                guard other.execute("BEGIN IMMEDIATE") else { return }
                try? await Task.sleep(for: .milliseconds(busyFor))
                other.execute("ROLLBACK")
            }
            let dies = Int.random(in: 0..<4, using: &random) == 0
            if dies {
                await harness.session.connect()
                try await Task.sleep(for: .milliseconds(Int.random(in: 0..<60, using: &random)))
            } else {
                _ = await harness.reconnect()
            }
            await interference?.value
            try harness.expectNothingLost()

            if dies || Int.random(in: 0..<3, using: &random) == 0 {
                harness = try await harness.relaunched()
            } else {
                await harness.session.disconnect()
            }
            if Int.random(in: 0..<6, using: &random) == 0 {
                // Page numbers start again, so earlier saved pages share numbers with new ones.
                nextPage = firstPage
                harness.pendant.wipe(leaving: record(.random(in: 1...60, using: &random)))
            } else {
                harness.pendant.append(record(.random(in: 0...40, using: &random)))
            }
        }

        // With the faults gone, the pendant ends up holding only its newest pages. It can take
        // a few syncs: an unreadable page has to arrive twice, a slow machine can cut a sync
        // short, and what is left of an app that died can still be in the way.
        await harness.session.disconnect()
        harness = try await harness.relaunched()
        for _ in 0..<20 where harness.pendant.storedPages.count > 9 {
            if case .failed = await harness.reconnect() { try await Task.sleep(for: .milliseconds(50)) }
        }
        try harness.expectNothingLost()
        #expect(harness.pendant.storedPages.count <= 9)
    }
}

/// What the store will vouch for, asked directly.
struct VerifiedPagesTests {
    private let info = PendantInfo(deviceID: 0x51, serialNumber: nil, firmwareVersion: nil, storageInstance: 7)

    private func holding(_ pages: ClosedRange<Int>) -> PendantStatus.Storage {
        PendantStatus.Storage(oldestPage: pages.lowerBound, newestPage: pages.upperBound, freePages: 95_232 - pages.count, totalPages: 95_232)
    }

    @Test func vouchesOnlyForAnUnbrokenRunOfFinishedPagesFromTheOldest() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        let pages = idlePages(0..<40).map(stored)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39)) == nil)

        // Saved, but the pendant could still have been writing any of them.
        try await store.save(pages, from: source)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39)) == nil)

        // Pages 0 to 19 arrive again as finished pages, except page 12.
        try await store.save(pages.prefix(20).filter { $0.index != 12 }, from: source, finishedBefore: 20)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.pages == 0...11)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(5...39))?.pages == 5...11)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(12...39)) == nil)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(13...39))?.pages == 13...19)
    }

    @Test func neverVouchesForThePageBeingWrittenOrTheFewBeforeIt() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(idlePages(0..<40).map(stored), from: source, finishedBefore: 40)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.pages == 0...30)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...15))?.pages == 0...6)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...9))?.pages == 0...0)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...8)) == nil)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...0)) == nil)
    }

    @Test func neverVouchesForAnotherPendantOrAnotherStorageInstance() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(idlePages(0..<40).map(stored), from: source, finishedBefore: 40)
        let wiped = PendantInfo(deviceID: 0x51, serialNumber: nil, firmwareVersion: nil, storageInstance: 8)
        let other = PendantInfo(deviceID: 0x52, serialNumber: nil, firmwareVersion: nil, storageInstance: 7)
        #expect(try await store.pagesSafeToFree(on: wiped, holding: holding(0...39)) == nil)
        #expect(try await store.pagesSafeToFree(on: other, holding: holding(0...39)) == nil)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.source == source)
    }

    @Test func storeInMemoryVouchesForNothing() async throws {
        let store = try PageStore(url: nil)
        try await store.save(idlePages(0..<40).map(stored), from: source, finishedBefore: 40)
        #expect(try await store.provenPageIndexes(from: source) == IndexSet(0..<40))
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39)) == nil)
    }

    @Test func unreadablePageCountsOnlyOnceTheSameBytesArriveTwice() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        var pages = idlePages(0..<40).map(stored)
        pages[2] = StoredPage(session: 1, run: 1, index: 2, body: Data())
        try await store.save(pages, from: source, finishedBefore: 40)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.pages == 0...1)

        // A different unreadable copy is no confirmation of the first.
        try await store.save([StoredPage(session: 1, run: 1, index: 2, body: Data([0xff]))], from: source, finishedBefore: 40)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.pages == 0...1)

        try await store.save([pages[2]], from: source, finishedBefore: 40)
        #expect(try await store.pagesSafeToFree(on: info, holding: holding(0...39))?.pages == 0...30)
    }
}

/// SplitMix64, so a failing seed fails again.
private struct SeededGenerator: RandomNumberGenerator {
    private var state: UInt64

    init(seed: UInt64) {
        state = seed
    }

    mutating func next() -> UInt64 {
        state &+= 0x9e37_79b9_7f4a_7c15
        var value = state
        value = (value ^ (value >> 30)) &* 0xbf58_476d_1ce4_e5b9
        value = (value ^ (value >> 27)) &* 0x94d0_49bb_1331_11eb
        return value ^ (value >> 31)
    }
}
