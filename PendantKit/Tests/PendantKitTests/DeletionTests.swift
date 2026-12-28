import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

// The intents behind these tests are the roadmap's deleting a recording everywhere, and the README's
// Safety section: what is hidden, what is erased from the phone and when, and that nothing else ever is.

private let day: TimeInterval = 24 * 60 * 60
/// The first of `twoConversations`, and what is between them and after them.
private let firstConversation = 0...8, secondConversation = 14...22

private extension Folder {
    var files: [URL] { ["", "-wal"].map { URL(filePath: database.path + $0) } }

    /// Whether any file still has these bytes, wherever they are in it.
    func holds(_ bytes: Data) -> Bool {
        files.contains { (try? Data(contentsOf: $0))?.range(of: bytes) != nil }
    }
}

private extension Harness {
    /// How often the app has asked what the pendant holds.
    var statusRequests: Int { pendant.receivedCommands.count { (try? ProtobufMessage($0).bytes(21)) != nil } }
}

private extension PageStore {
    func delete(_ pages: ClosedRange<Int>, at now: Date = .now) throws {
        let recording = try #require(try recordings().first { $0.pages == pages })
        try delete([recording], at: now)
    }

    /// Nothing but pages is kept here, so every deletion counts as cleaned.
    @discardableResult
    func eraseDue(at now: Date = .now) throws -> [Deletion] { try eraseDue(deletions(), at: now) }

    func eraseNow(at now: Date = .now) throws {
        for recording in try recentlyDeleted(at: now) { try eraseSoon(recording, at: now) }
        try eraseDue(at: now)
    }
}

/// Two conversations that share no sound: the first has every other packet of the speech, the second the rest.
private let unlikeConversations: [SimulatedPendant.Page] = {
    let speech = SimulatedPendant.speech.enumerated()
    return SimulatedPendant.audioPages(speech.filter { $0.offset % 2 == 0 }.map(\.element), firstIndex: 0, startingAt: start)
        + SimulatedPendant.audioPages(speech.filter { $0.offset % 2 == 1 }.map(\.element), firstIndex: 14, startingAt: start + 3600)
}()

/// A piece from the middle of a page's sound.
private func piece(of page: SimulatedPendant.Page) -> Data { Data(page.body.dropFirst(200).prefix(64)) }

@Suite(.timeLimit(.minutes(1))) struct DeletionTests {
    // MARK: The page database and other versions of the app

    @Test func aDatabaseFromANewerAppIsRefusedAndLeftAsItIs() async throws {
        let folder = Folder()
        try await PageStore(url: folder.database).save(twoConversations().map(stored), from: source)
        let database = Database(folder.database)
        #expect(database.execute("PRAGMA user_version = 4; PRAGMA wal_checkpoint(TRUNCATE)"))
        let before = try Data(contentsOf: folder.database)

        #expect(throws: StorageError.newerApp) { try PageStore(url: folder.database) }
        #expect(database.count("PRAGMA user_version") == 4)
        #expect(try Data(contentsOf: folder.database) == before)
    }

    /// Version 2 is on iPhones already and looks at no version, so the file itself has to stop it.
    @Test func theAppBeforeThisOneCannotOpenItsDatabaseNorStampItsVersion() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(twoConversations().map(stored), from: source)
        try await store.delete(firstConversation)

        let older = Database(folder.database)
        #expect(!older.execute(OlderVersion.version2Opens))
        #expect(older.count("PRAGMA user_version") == 3)
        #expect(try await PageStore(url: folder.database).recordings().map(\.pages) == [secondConversation])
    }

    @Test func aDatabaseFromTheAppBeforeKeepsEveryPageRowAndNote() async throws {
        let folder = Folder(), newer = folder.url.appending(path: "newer.sqlite")
        let made = try PageStore(url: newer)
        try await made.save(twoConversations().map(stored), from: source, finishedBefore: 23)
        let recordings = try await made.recordings()
        let missed = try await made.noteMisses(of: DownloadReport(
            offered: 0..<26, arrived: [25], stoppedAt: nil, isConclusive: true, lostArrivals: [], arrivals: 0,
            connection: 1, endedAt: start
        ), from: source)
        #expect(missed?.pages == 2)
        let older = OlderVersion.version2(folder.database, savedBy: newer)
        #expect(older.count("SELECT count(*) FROM page_sound") == 18)
        #expect(older.execute("CREATE TABLE saved AS SELECT rowid AS row, * FROM page"))

        for _ in 0..<2 {
            let store = try PageStore(url: folder.database)
            #expect(older.count("SELECT count(*) FROM page_times") == 18)
            #expect(try await store.recordings() == recordings)
            #expect(try await store.provenPageIndexes(from: source) == IndexSet(0...22))
            #expect(try await store.heldUpAudio(offered: 0..<26, arrived: [25], from: source) == missed)
        }
        #expect(older.count("SELECT count(*) FROM (SELECT rowid, * FROM page INTERSECT SELECT * FROM saved)") == 24)
        #expect(older.count("PRAGMA user_version") == 3)
    }

    // MARK: Hiding and putting back

    @Test func aDeletedRecordingIsHiddenAtOnceAndAfterARelaunchUntilItIsPutBack() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(twoConversations().map(stored), from: source)
        let recordings = try await store.recordings()
        try await store.delete(firstConversation)

        for store in [store, try PageStore(url: folder.database)] {
            #expect(try await store.recordings().map(\.pages) == [secondConversation])
            let deleted = try await store.recentlyDeleted()
            #expect(deleted.map(\.startedAt) == [start])
            #expect(abs(try #require(deleted.first).duration - 11.74) < 0.001)
        }
        try await store.putBack(try #require(try await store.recentlyDeleted().first))
        for store in [store, try PageStore(url: folder.database)] {
            #expect(try await store.recordings() == recordings)
            #expect(try await store.recentlyDeleted().isEmpty)
        }
        // Not even much later is anything erased of what was put back.
        #expect(try await store.eraseDue(at: .now + 400 * day).isEmpty)
        #expect(try await store.recordings() == recordings)
    }

    /// Two phones can delete the same recording, the second before it has heard of the first.
    @Test func puttingBackUndoesEveryDeletionThatHidesTheRecording() async throws {
        let store = try PageStore(url: nil)
        try await store.save(twoConversations().map(stored), from: source)
        try await store.delete(firstConversation)
        try await store.agree(with: "server")
        try await store.follow([Deletion(source: source, pages: 4...8, askedAt: .now, serverStatus: .waiting)], from: "server")

        let deleted = try await store.recentlyDeleted()
        #expect(deleted.map(\.deletions.count) == [2])
        try await store.putBack(try #require(deleted.first))
        #expect(try await store.recordings().map(\.pages) == [secondConversation, firstConversation])
    }

    /// They were asked for at one moment, so nothing else about them says which comes first.
    @Test func whatIsDeletedTogetherIsListedLatestFirst() async throws {
        let ids = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"].compactMap(UUID.init)
        for ids in [ids, ids.reversed()] {
            let now = Date.now
            let deletions = zip(ids, [firstConversation, secondConversation]).map {
                Deletion(id: $0, source: source, pages: $1, askedAt: now, serverStatus: .waiting)
            }
            let store = try PageStore(url: nil)
            try await store.save(twoConversations().map(stored), from: source)
            try await store.agree(with: "server")
            try await store.follow(deletions, from: "server")
            #expect(try await store.recentlyDeleted().map(\.deletions.first?.pages) == [secondConversation, firstConversation])
        }
    }

    @Test func aDeletionCannotBePutBackOnceItsTimeIsOver() async throws {
        let store = try PageStore(url: nil)
        try await store.save(twoConversations().map(stored), from: source)
        let now = Date.now
        try await store.delete(firstConversation, at: now)
        let shown = try #require(try await store.recentlyDeleted(at: now + 29.9 * day).first)

        #expect(try await store.recentlyDeleted(at: now + 30 * day).isEmpty)
        await #expect(throws: PageStore.TooLate.self) { try await store.putBack(shown, at: now + 30 * day) }
        #expect(try await store.recordings().map(\.pages) == [secondConversation])
        try await store.putBack(shown, at: now + 29.9 * day)
        #expect(try await store.recordings().count == 2)
    }

    /// "Delete now" erases right after it noted when, whichever part of a millisecond that was.
    @Test(arguments: 0..<10) func whatIsDueFromNowOnIsErasedAtOnce(tenth: Int) async throws {
        let store = try PageStore(url: nil), now = start + Double(tenth) / 10_000
        try await store.save(twoConversations().map(stored), from: source)
        try await store.heard(.init(oldestPage: 100, newestPage: 200, freePages: 1, totalPages: 95_232), from: source, at: now)
        try await store.delete(firstConversation, at: now)
        try await store.eraseSoon(try #require(try await store.recentlyDeleted(at: now).first), at: now)
        let due = try await store.deletions().filter { $0.isDue(at: now) }
        #expect(try await store.eraseDue(due, at: now).map(\.pages) == [firstConversation])
    }

    /// A server can list pages that no phone ever had. Going through them one by one would take hours.
    @Test func aDeletionOfVeryManyPagesIsListedByThoseThatAreHere() async throws {
        let store = try PageStore(url: nil)
        try await store.save(twoConversations().map(stored), from: source)
        try await store.agree(with: "server")
        try await store.follow([
            Deletion(source: source, pages: 14...4_000_000_000, askedAt: .now, serverStatus: .waiting),
            Deletion(source: source, pages: 3_000_000_000...(.max), askedAt: .now, serverStatus: .waiting),
        ], from: "server")

        let deleted = try #require(try await store.recentlyDeleted().first)
        #expect(deleted.startedAt == start.addingTimeInterval(3600))
        #expect(deleted.deletions.count == 2)
        #expect(try await store.recordings().map(\.pages) == [firstConversation])
    }

    // MARK: Agreeing with a server

    /// The approved 30 days begin at Delete, whenever the server hears of it.
    @Test func theServersLaterDeadlineDoesNotMoveTheFirstOne() async throws {
        let store = try PageStore(url: nil)
        try await store.save(twoConversations().map(stored), from: source)
        // The database keeps whole milliseconds.
        let now = Date(timeIntervalSince1970: Date.now.timeIntervalSince1970.rounded())
        try await store.delete(firstConversation, at: now)
        try await store.agree(with: "server")
        func heard(_ days: Double, _ status: Deletion.ServerStatus = .waiting) async throws -> Deletion {
            let asked = try #require(try await store.deletions().first)
            try await store.follow([Deletion(
                id: asked.id, source: source, pages: firstConversation, askedAt: now + (days - 30) * day, eraseAfter: now + days * day,
                serverStatus: status
            )], from: "server", at: now + 29 * day)
            return try #require(try await store.deletions().first)
        }
        let late = try await heard(59)
        #expect(late.eraseAfter == now + 30 * day)
        #expect(!late.waitsForServer(at: now + 29.9 * day))
        #expect(late.waitsForServer(at: now + 30 * day))
        // One that the server erases sooner is over sooner.
        #expect(try await heard(29.5).eraseAfter == now + 29.5 * day)
        #expect(!(try await heard(29, .erasing).waitsForServer(at: now + 90 * day)))
    }

    // MARK: Erasing, and what the pendant still holds

    /// Clearing needs the phone's proven copy, so it stays until the pendant's own answer shows the page is gone.
    @Test func whatThePendantStillHoldsIsKeptHiddenThenClearedAndErased() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        try await harness.store.eraseNow()

        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
        #expect(try await harness.store.unfinished() == (1, 0))
        #expect(try await harness.store.recordings().map(\.pages) == [secondConversation])

        harness.pendant.setFaults(.init())
        let next = try await harness.relaunched()
        _ = await next.reconnect()
        // The page being written and the 8 before it stay on the pendant, as without a deletion.
        #expect(next.pendant.storedPages.map(\.index) == Array(15...23))
        try next.expectNothingLost()
        #expect(try await next.store.eraseDue().map(\.pages) == [firstConversation])
        #expect(try await next.store.savedPageIndexes(from: source) == IndexSet(9...22))
        #expect(try await next.store.unfinished() == (0, 0))
        #expect(try await next.store.recordings().map(\.pages) == [secondConversation])
    }

    /// What someone deletes is what they could see. The rest of the conversation shows as it arrives.
    @Test func whatIsDeletedDuringASyncStaysHiddenWhenItArrivesAgain() async throws {
        var faults = SimulatedPendant.Faults()
        faults.disconnectBeforePage = 5
        let harness = try Harness(twoConversations(), faults: faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(0...4)
        #expect(try await harness.store.recordings().isEmpty)

        _ = await harness.reconnect()
        #expect(try await harness.store.recordings().map(\.pages) == [secondConversation, 5...8])
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(5...22))
    }

    /// Another phone deleted it before this one had copied it from the pendant.
    @Test func pagesOfADeletedRecordingArriveHiddenAndAreClearedAndErased() async throws {
        let harness = try Harness(twoConversations())
        try await harness.store.agree(with: "server")
        try await harness.store.follow(
            [Deletion(source: source, pages: firstConversation, askedAt: .now, eraseAfter: .now, serverStatus: .erased)], from: "server"
        )
        #expect(try await harness.store.eraseDue().count == 1)
        _ = await harness.outcome { await harness.session.connect() }

        #expect(try await harness.store.recordings().map(\.pages) == [secondConversation])
        #expect(try await harness.store.recentlyDeleted().isEmpty)
        #expect(harness.pendant.storedPages.map(\.index) == Array(15...23))
        try harness.expectNothingLost()
        #expect(try await harness.store.eraseDue().map(\.pages) == [firstConversation])
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(9...22))
    }

    @Test func aPendantThatStaysAwayHoldsUpErasingForThirtyDaysAndItsLateCopyIsErasedToo() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        let now = Date.now
        try await harness.store.delete(firstConversation, at: now)

        #expect(try await harness.store.eraseDue(at: now + 59.9 * day).isEmpty)
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
        #expect(try await harness.store.eraseDue(at: now + 60.1 * day).count == 1)
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(9...22))

        harness.pendant.setFaults(.init())
        let returned = try await harness.relaunched()
        // The copy that arrives first is what the pendant is cleared by.
        _ = await returned.reconnect()
        #expect(try await returned.store.recordings().map(\.pages) == [secondConversation])
        #expect(returned.pendant.storedPages.map(\.index) == Array(15...23))
        try returned.expectNothingLost()
        #expect(try await returned.store.eraseDue(at: now + 61 * day).count == 1)
        #expect(try await returned.store.savedPageIndexes(from: source) == IndexSet(9...22))
    }

    /// A pendant heard after the time was over still needs the copy, however late it is.
    @Test func aCopyIsKeptWhileItsPendantIsHeardAndHoldsThePage() async throws {
        let store = try PageStore(url: nil)
        try await store.save(twoConversations().map(stored), from: source)
        let now = Date.now
        let holdsAll = PendantStatus.Storage(oldestPage: 0, newestPage: 23, freePages: 1, totalPages: 100)
        try await store.delete(firstConversation, at: now)
        try await store.heard(holdsAll, from: source, at: now + 90 * day)
        #expect(try await store.eraseDue(at: now + 91 * day).isEmpty)
        // Pages 0 to 3 are gone from it, and 4 is its oldest.
        try await store.heard(.init(oldestPage: 4, newestPage: 23, freePages: 5, totalPages: 100), from: source, at: now + 92 * day)
        #expect(try await store.eraseDue(at: now + 92 * day).isEmpty)
        #expect(try await store.savedPageIndexes(from: source) == IndexSet(4...23))
        // Another pendant's answer says nothing about this one.
        try await store.heard(.init(oldestPage: 90, newestPage: 95, freePages: 5, totalPages: 100), from: .init(deviceID: 0x52, storageInstance: 7), at: now + 92 * day)
        #expect(try await store.eraseDue(at: now + 93 * day).isEmpty)
        #expect(try await store.savedPageIndexes(from: source) == IndexSet(4...23))
    }

    /// A wiped pendant numbers its pages from the start again.
    @Test func wipingThePendantLetsItsOldPagesBeErasedAndSparesNewOnesWithTheSameNumbers() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        harness.pendant.wipe(leaving: SimulatedPendant.audioPages(
            SimulatedPendant.speech, firstIndex: 0, startingAt: start.addingTimeInterval(7200)
        ) + [SimulatedPendant.telemetryPage(9, at: start.addingTimeInterval(8000))])
        _ = await harness.reconnect()
        try await harness.store.eraseNow()

        let wiped = PageStore.Source(deviceID: 0x51, storageInstance: 8)
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(9...22))
        #expect(try await harness.store.savedPageIndexes(from: wiped) == IndexSet(0...8))
        #expect(try await harness.store.recordings().map(\.source) == [wiped, source])
    }

    /// Updates the pendant sends on its own can be old, and name no pendant.
    @Test func onlyAnswersToThisAppsOwnQuestionsShowThatAPageIsGone() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        faults.unnamedReplies = [.status]
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        harness.pendant.setPages(Array(twoConversations().suffix(9)))
        harness.pendant.reportStatus()
        try await Task.sleep(for: .milliseconds(100))
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))

        faults.unnamedReplies = []
        harness.pendant.setFaults(faults)
        _ = await harness.reconnect()
        #expect(try await harness.store.eraseDue().count == 1)
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(9...22))
    }

    /// What the pendant holds counts only beside its answer to who it is, whichever comes first.
    @Test func bothAnswersToAQuestionCountInEitherOrder() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        faults.answersInfoLast = true
        harness.pendant.setFaults(faults)
        harness.pendant.setPages(Array(twoConversations().suffix(9)))
        _ = await harness.reconnect()
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(9...22))
    }

    /// Who it is, or what it holds, in an answer that says it failed.
    @Test(arguments: [SimulatedPendant.Reply.info, .status]) func aFailedAnswerShowsNothing(reply: SimulatedPendant.Reply) async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        faults.refusedReplies = [reply]
        harness.pendant.setFaults(faults)
        let left = Array(twoConversations().suffix(9))
        if reply == .info { harness.pendant.wipe(leaving: left) } else { harness.pendant.setPages(left) }
        _ = await harness.outcome { await harness.session.sync() }
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    @Test func anAnswerThatComesAgainShowsNothing() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        harness.pendant.setPages(Array(twoConversations().suffix(9)))
        harness.pendant.answerAgain(.status)
        try await Task.sleep(for: .milliseconds(100))
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    /// It says twice what it holds, each time something else, before it says who it is.
    @Test func answersThatDoNotAgreeShowNothing() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        faults.unansweredRequests = [.info]
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.sync() }
        faults.unansweredRequests = []
        harness.pendant.setFaults(faults)
        harness.pendant.setPages(Array(twoConversations().suffix(9)))
        harness.pendant.answerAgain(.status)
        harness.pendant.answerAgain(.info)
        try await Task.sleep(for: .milliseconds(100))
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    /// What the pendant holds counts only beside its answer to who it is, asked just before.
    @Test func aPendantWipedWhileConnectedIsNotTakenForTheOneWhosePagesAreGone() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)

        faults.unnamedReplies = [.info]
        harness.pendant.setFaults(faults)
        harness.pendant.wipe(leaving: SimulatedPendant.audioPages(
            SimulatedPendant.speech, firstIndex: 30, startingAt: start.addingTimeInterval(7200)
        ))
        _ = await harness.outcome { await harness.session.sync() }
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    /// A pendant can be wiped after the app stopped waiting for its answer, and its pages have no name on them.
    @Test(arguments: [SimulatedPendant.Reply.info, .status]) func anAnswerAfterTheSyncGaveUpShowsNothing(late: SimulatedPendant.Reply) async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        faults.unansweredRequests = [late]
        harness.pendant.setFaults(faults)
        guard case .failed = await harness.outcome({ await harness.session.sync() }) else { throw CocoaError(.featureUnsupported) }

        faults.unansweredRequests = []
        harness.pendant.setFaults(faults)
        wipe(harness.pendant)
        harness.pendant.answerAgain(late)
        try await Task.sleep(for: .milliseconds(100))
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    /// The pages stop, the app asks why, and they go on before both answers are there.
    @Test func anAnswerAfterTheDownloadWentOnShowsNothing() async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(firstConversation)
        // Pages the phone has twice are offered again only while it can't prove them.
        let next = SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 23, startingAt: start + 7200)
            + [SimulatedPendant.telemetryPage(32, at: start + 8000)]
        harness.pendant.setPages(Array(twoConversations().dropLast()) + next)
        faults.stopsAtPage = 26
        harness.pendant.setFaults(faults)
        let asked = harness.statusRequests
        await harness.session.sync()
        while harness.statusRequests == asked { try await Task.sleep(for: .milliseconds(5)) }
        faults.unansweredRequests = [.status]
        harness.pendant.setFaults(faults)
        while harness.statusRequests == asked + 1 { try await Task.sleep(for: .milliseconds(5)) }

        harness.pendant.sendStoppedPage()
        wipe(harness.pendant)
        faults.unansweredRequests = []
        harness.pendant.setFaults(faults)
        harness.pendant.answerAgain(.status)
        faults.unansweredRequests = [.info, .status]
        harness.pendant.setFaults(faults)
        _ = await harness.outcome {}
        try await harness.store.eraseNow()
        #expect(try await harness.store.savedPageIndexes(from: source).contains(integersIn: 0...22))
    }

    /// It says that a page is gone which it was not told to clear. Freeing stops over that answer, and nothing
    /// is erased by it either.
    @Test(arguments: [false, true]) func anAnswerThatDoesNotFitWhatWasFreedShowsNothing(answersInfoLast: Bool) async throws {
        let harness = try Harness(twoConversations())
        var faults = SimulatedPendant.Faults()
        faults.freeing = .refused
        harness.pendant.setFaults(faults)
        _ = await harness.outcome { await harness.session.connect() }
        try await harness.store.delete(secondConversation)
        let next = try await harness.relaunched()
        faults.freeing = .excessive
        faults.answersInfoLastOnceFreed = answersInfoLast
        next.pendant.setFaults(faults)
        _ = await next.outcome { await next.session.connect() }
        // The last answer may come after the sync ended over the first.
        try await Task.sleep(for: .milliseconds(100))
        #expect(next.freeingRequests == [14])
        #expect(next.pendant.storedPages.first?.index == 16)
        try await next.store.eraseNow()
        #expect(try await next.store.savedPageIndexes(from: source) == IndexSet(0...22))
    }

    /// As a factory reset, with a recording since.
    private func wipe(_ pendant: SimulatedPendant) {
        pendant.wipe(leaving: SimulatedPendant.audioPages(SimulatedPendant.speech, firstIndex: 30, startingAt: start + 7200))
    }

    // MARK: What erasing leaves

    @Test func erasedSoundIsInNeitherThePageDatabaseNorItsJournal() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(unlikeConversations.map(stored), from: source)
        let recordings = try await store.recordings()
        let (kept, deleted) = (try #require(recordings.first), try #require(recordings.last))
        let sound = try await store.opusPackets(in: kept)
        func pieces(_ recording: Recording) -> [Data] {
            unlikeConversations.filter { recording.pages.contains($0.index) }.map(piece).filter { $0.count == 64 }
        }
        try await store.heard(.init(oldestPage: 23, newestPage: 23, freePages: 99, totalPages: 100), from: source)
        try await store.delete([deleted])
        #expect(pieces(deleted).count == 4 && pieces(deleted).allSatisfy(folder.holds))

        try await store.eraseNow()
        #expect(!pieces(deleted).contains(where: folder.holds))
        #expect(pieces(kept).allSatisfy(folder.holds))
        #expect(Database(folder.database).count("SELECT count(*) FROM page_times WHERE page_index <= \(deleted.pages.upperBound)") == 0)
        #expect(try await store.opusPackets(in: kept) == sound)
    }

    /// Something else reading the file keeps the journal from being emptied, and the pages were in it.
    @Test func anEraseThatCouldNotBeFinishedIsFinishedTheNextTime() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save(unlikeConversations.map(stored), from: source)
        let deleted = try #require(try await store.recordings().last)
        let sound = piece(of: unlikeConversations[0])
        try await store.heard(.init(oldestPage: 23, newestPage: 23, freePages: 99, totalPages: 100), from: source)
        try await store.delete([deleted])
        // Another phone deleted its end, and that is no second recording.
        let end = deleted.pages.upperBound...deleted.pages.upperBound
        try await store.agree(with: "server")
        try await store.follow([Deletion(source: source, pages: end, askedAt: .now, serverStatus: .waiting)], from: "server")
        let reader = Database(folder.database)
        #expect(reader.execute("BEGIN") && reader.count("SELECT count(*) FROM page") == unlikeConversations.count)

        await #expect(throws: StorageError.self) { try await store.eraseNow() }
        #expect(folder.holds(sound))
        #expect(try await store.deletions().map(\.erasedAt) == [nil, nil])
        // The pendant has cleared it, so only the file is in the way.
        #expect(try await store.unfinished() == (0, 1))
        #expect(reader.execute("COMMIT"))

        let relaunched = try PageStore(url: folder.database)
        #expect(try await relaunched.eraseDue().count == 2)
        #expect(!folder.holds(sound))
        #expect(try await relaunched.deletions().allSatisfy { $0.erasedAt != nil })
        #expect(try await relaunched.unfinished() == (0, 0))
    }

    /// Many recordings, pendants, wipes, deletions and clocks in an order nobody thought of. One after another,
    /// because each waits for the drive hundreds of times, and all at once held up tests with a deadline.
    @Test(.serialized, arguments: 1...12) func nothingButDueDeletionsIsEverErased(seed: UInt64) async throws {
        var chance = Chance(seed: seed)
        let folder = Folder()
        var store = try PageStore(url: folder.database)
        var now = start
        /// What each pendant holds: its storage, its oldest page and the next it will write.
        var pendants: [UInt64: (instance: UInt64, oldest: Int, next: Int)] = [1: (1, 0, 0), 2: (1, 0, 0)]
        var lastHeard: [UInt64: Date] = [:]
        var onPhone: [PageStore.Source: [Int: Data]] = [:]
        var erased = 0
        /// What was asked for, as it was asked. What the store noted of it is part of what is tested.
        var asked: [UUID: (source: PageStore.Source, pages: ClosedRange<Int>, due: Date, isUndone: Bool)] = [:]

        /// Right after erasing, while the pendants and the clock are what they were.
        func checkWhatIsGone() async throws {
            for (source, pages) in onPhone {
                let left = try await store.savedPageIndexes(from: source)
                for index in pages.keys where !left.contains(index) {
                    let due = asked.values.filter { $0.source == source && $0.pages.contains(index) && !$0.isUndone }.map(\.due).min()
                    let pendant = pendants[source.deviceID]!
                    let isHeld = pendant.instance == source.storageInstance && index >= pendant.oldest
                    try #require(due.map { $0 <= now } == true, "page \(index) was erased without a deletion that was due")
                    let waited = now.timeIntervalSince(max(due!, lastHeard[source.deviceID] ?? .distantPast))
                    #expect(!isHeld || waited >= 30 * day, "page \(index) was erased while its pendant still held it")
                    onPhone[source]?[index] = nil
                    erased += 1
                }
            }
        }
        func checkWhatIsLeft() throws {
            let database = Database(folder.database)
            var expected = 0
            for (source, pages) in onPhone {
                expected += pages.count
                for (index, body) in pages {
                    let copies = database.count("""
                        SELECT count(*) FROM page WHERE body = ? AND page_index = \(index)
                        AND device_id = \(source.deviceID) AND storage_instance = \(source.storageInstance)
                        """, body)
                    #expect(copies == 1, "page \(index) changed")
                }
            }
            #expect(database.count("SELECT count(*) FROM page") == expected)
        }

        for step in 0..<120 {
            let device = UInt64(chance.below(2) + 1)
            var pendant = pendants[device]!
            let source = PageStore.Source(deviceID: device, storageInstance: pendant.instance)
            now += Double(chance.below(3 * 24 * 60)) * 60
            switch chance.below(9) {
            case 0, 1, 2:
                let pages = SimulatedPendant.audioPages(
                    Array(SimulatedPendant.speech.prefix(60 + chance.below(300))), firstIndex: pendant.next, startingAt: now
                )
                pendant.next = pages.last!.index + 1
                try await store.save(pages.map(stored), from: source, finishedBefore: pendant.next)
                for page in pages { onPhone[source, default: [:]][page.index] = page.body }
            case 3:
                pendant.oldest += chance.below(pendant.next - pendant.oldest + 1)
            case 4:
                try await store.heard(.init(oldestPage: pendant.oldest, newestPage: pendant.next, freePages: 1, totalPages: 9999), from: source, at: now)
                lastHeard[device] = now
            case 5:
                if chance.below(4) == 0 { pendant = (pendant.instance + 1, 0, 0) }
            case 6:
                if let recording = try await store.recordings().randomElement(using: &chance) {
                    let id = try #require(try await store.delete([recording], at: now).first).id
                    asked[id] = (recording.source, recording.pages, now + 30 * day, false)
                }
            case 7:
                if let deleted = try await store.recentlyDeleted(at: now).randomElement(using: &chance) {
                    let isPutBack = chance.below(2) == 0
                    if isPutBack { try await store.putBack(deleted, at: now) } else { try await store.eraseSoon(deleted, at: now) }
                    for id in deleted.deletions.map(\.id) { if isPutBack { asked[id]?.isUndone = true } else { asked[id]?.due = now } }
                }
            default:
                if chance.below(4) == 0 { store = try PageStore(url: folder.database) }
                if chance.below(6) == 0 { now += 40 * day }
            }
            pendants[device] = pendant
            try await store.eraseDue(at: now)
            try await checkWhatIsGone()
            if step % 10 == 0 { try checkWhatIsLeft() }
        }
        // Everything deleted goes in the end, and nothing else with it.
        now += 100 * day
        try await store.eraseDue(at: now)
        try await checkWhatIsGone()
        try checkWhatIsLeft()
        for (source, pages, _, _) in asked.values.filter({ !$0.isUndone }) {
            #expect(try await store.savedPageIndexes(from: source).isDisjoint(with: IndexSet(pages)))
        }
        #expect(erased > 0)
    }
}

/// The same choices for the same seed.
private struct Chance: RandomNumberGenerator {
    private var state: UInt64
    init(seed: UInt64) { state = seed }

    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var mixed = state
        mixed = (mixed ^ (mixed >> 30)) &* 0xBF58_476D_1CE4_E5B9
        mixed = (mixed ^ (mixed >> 27)) &* 0x94D0_49BB_1331_11EB
        return mixed ^ (mixed >> 31)
    }

    mutating func below(_ limit: Int) -> Int { Int.random(in: 0..<limit, using: &self) }
}
