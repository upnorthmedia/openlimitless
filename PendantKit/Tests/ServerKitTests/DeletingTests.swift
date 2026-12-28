import Foundation
import os
import PendantSimulator
import Testing
@testable import PendantKit
@testable import ServerKit

// The intents behind these tests are the roadmap's deleting a recording everywhere and its rules: hidden
// at once, sent when the server answers, followed from elsewhere, erased with everything made from it,
// and nothing else ever erased.

private let day: TimeInterval = 24 * 60 * 60
private let saved = threeConversations.dropLast()

private func pages(_ range: ClosedRange<Int>) -> [SimulatedPendant.Page] { saved.filter { range.contains($0.index) } }
private func pages(without range: ClosedRange<Int>) -> [SimulatedPendant.Page] { saved.filter { !range.contains($0.index) } }

private extension Recording {
    var key: RecordingKey { .init(pendantId: source.deviceID, storageInstance: source.storageInstance, firstPage: pages.lowerBound) }
}

private extension TranscriptCache {
    /// Keeps everyone else who needs the cache waiting.
    func hold(until goOn: DispatchSemaphore) { goOn.wait() }
}

@MainActor @Suite(.timeLimit(.minutes(1)), LeavesNothingRunning())
struct DeletingTests {
    private let server = PageServer()

    private func backUp(_ phone: Phone) async {
        phone.backup.isInForeground = true
        await phone.backup.start().value
    }

    // MARK: With a server

    @Test(arguments: [false, true]) func whatIsDeletedHereIsDeletedOnTheServer(wasBackedUp: Bool) async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        if wasBackedUp { await phone.finishBackup() }
        let recording = phone.recordings[1]
        try await phone.deletions.delete([recording])
        #expect(try await phone.store.recordings() == [phone.recordings[0], phone.recordings[2]])
        await backUp(phone)

        #expect(server.deletions.map(\.pages) == [recording.pages])
        #expect(server.deletions.map(\.status) == ["waiting"])
        #expect(server.pages == onServer(pages(without: recording.pages)))
        #expect(isBackedUp(phone.status))
        #expect(!phone.deletions.isWaitingForServer)
        // The server heard first, so nothing of it was sent.
        if !wasBackedUp { #expect(!server.uploads.joined().contains { recording.pages.contains($0.index) }) }
    }

    @Test func puttingBackBringsItBackOnTheServerToo() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        try await phone.deletions.delete([phone.recordings[0]])
        await backUp(phone)
        try await phone.deletions.putBack(try #require(phone.deletions.recentlyDeleted.first))
        #expect(try await phone.store.recordings() == phone.recordings)
        #expect(!isBackedUp(phone.status))
        await backUp(phone)

        #expect(server.deletions.map(\.status) == ["undone"])
        #expect(server.pages == onServer(saved))
        #expect(isBackedUp(phone.status))
    }

    @Test func deletingNowErasesOnTheServerAndHereOnceThePendantIsCleared() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[2]
        await phone.finishBackup()
        try await phone.deletions.delete([recording])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        #expect(phone.deletions.recentlyDeleted.isEmpty)
        #expect(phone.deletions.waitingForPendant == 1)
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["erased"])
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(saved.map(\.index)))

        try await phone.pendantHasCleared(before: recording.pages.upperBound + 1)
        #expect(phone.deletions.waitingForPendant == 0)
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: recording.pages).map(\.index)))
        await phone.backup.refresh()
        #expect(isBackedUp(phone.status))
        // Not even the row numbers the backup goes by have to be asked about again.
        let checks = server.checks.count
        let reopened = try await phone.reopened()
        await backUp(reopened)
        #expect(server.checks.count == checks)
        #expect(isBackedUp(reopened.status))
    }

    /// The deletion is sent while an upload with its pages is out.
    @Test func deletingDuringAnUploadLeavesNothingOfItBackedUp() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[2]
        let (arrived, goOn) = (OSAllocatedUnfairLock(initialState: false), DispatchSemaphore(value: 0))
        server.fail { upload, _ in
            if upload == 1 {
                arrived.withLock { $0 = true }
                goOn.wait()
            }
            return nil
        }
        phone.backup.isInForeground = true
        while !arrived.withLock({ $0 }) { try await Task.sleep(for: .milliseconds(5)) }
        #expect(server.uploads[0].contains { recording.pages.contains($0.index) })
        try await phone.deletions.delete([recording])
        goOn.signal()
        await phone.backup.run?.value

        #expect(server.deletions.map(\.pages) == [recording.pages])
        #expect(server.pages == onServer(pages(without: recording.pages)))
        #expect(isBackedUp(phone.status))
        // Put back, it isn't taken for backed up before the server has said so.
        phone.backup.isInForeground = false
        server.isAway = true
        try await phone.deletions.putBack(try #require(phone.deletions.recentlyDeleted.first))
        await phone.backup.refresh()
        #expect(phone.backup.state(of: recording) == .waiting)
    }

    @Test func uploadsThatIOSHasNotSentYetAreStoppedAndTheirFilesRemoved() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server, handsOver: true)
        server.fail { _, _ in .noAnswer }
        await phone.backup.start().value
        while server.uploads.count < 2 { try await Task.sleep(for: .milliseconds(5)) }
        let before = try #require(phone.filesOnTheirWay)
        // The oldest is in the first upload only.
        let recording = phone.recordings[2]
        // JSON writes a slash in another way.
        let body = try #require(pages(recording.pages)[1].body.base64EncodedString().split(separator: "/").max { $0.count < $1.count })
        #expect(try phone.holds(Data(body.utf8)))

        try await phone.deletions.delete([recording])
        #expect(!(try phone.holds(Data(body.utf8))))
        await phone.backup.run?.value
        // The others stay on their way, and what was in a stopped one goes along again.
        let left = try #require(phone.filesOnTheirWay)
        #expect(!Set(before).isDisjoint(with: left))
        var handedOver = IndexSet()
        for delivery in try #require(await phone.backup.uploads?.deliveries()) { handedOver.formUnion(delivery.rows) }
        #expect(handedOver == (try phone.rows(of: pages(without: recording.pages))))
    }

    /// Pages that were read for iOS just before the deletion are not in any file yet.
    @Test func pagesReadForIOSBeforeTheDeletionHoldUpErasingAndAreStopped() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server, handsOver: true)
        server.fail { _, _ in .noAnswer }
        try await phone.pendantHasCleared(before: 10_000)
        // The newest goes first, so it is in what was read.
        let recording = phone.recordings[0], rows = try phone.rows(of: pages(recording.pages))
        let (read, didRead) = AsyncStream<Void>.makeStream(), (going, goOn) = AsyncStream<Void>.makeStream()
        phone.backup.hasReadBatch = {
            didRead.finish()
            for await _ in going {}
        }
        let backingUp = phone.backup.start()
        for await _ in read {}
        try await phone.store.delete([recording])
        try await phone.store.eraseSoon(try #require(try await phone.store.recentlyDeleted().first))
        let tidying = Task { await phone.deletions.tidy() }
        // Time to erase it, if nothing holds that up.
        try await Task.sleep(for: .milliseconds(200))
        #expect(try await phone.store.deletions().map(\.erasedAt) == [nil])
        #expect(phone.filesOnTheirWay?.isEmpty != false)

        goOn.finish()
        await tidying.value
        await backingUp.value
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
        let deliveries = try #require(await phone.backup.uploads?.deliveries())
        #expect(!deliveries.isEmpty && deliveries.allSatisfy { $0.rows.isDisjoint(with: rows) })
        // JSON writes a slash in another way.
        for page in pages(recording.pages) {
            let body = try #require(page.body.base64EncodedString().split(separator: "/").max { $0.count < $1.count })
            #expect(!(try phone.holds(Data(body.utf8))))
        }
    }

    // MARK: While the server is away

    @Test func everythingDoneWhileTheServerIsAwayIsSentOnceItAnswers() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server, firstRetry: .milliseconds(20))
        await phone.finishBackup()
        let (first, second, third) = (phone.recordings[0], phone.recordings[1], phone.recordings[2])
        try await phone.deletions.delete([first])
        await phone.backup.run?.value
        server.isAway = true

        // The first is put back and deleted again. An undo that came last would undo that too.
        try await phone.deletions.putBack(try #require(phone.deletions.recentlyDeleted.first))
        try await phone.deletions.delete([first, second])
        try await phone.deletions.delete([third])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        try await phone.pendantHasCleared(before: 10_000)
        await phone.backup.run?.value
        #expect(phone.deletions.isWaitingForServer)
        #expect(try await phone.store.recordings().isEmpty)
        // This phone erases its own without waiting.
        #expect(!(try await phone.store.savedPageIndexes(from: source)).contains(third.pages.lowerBound))

        server.isAway = false
        await phone.wait { !phone.deletions.isWaitingForServer }
        await phone.backup.run?.value
        #expect(server.deletionRequests.dropFirst() == [
            "POST /v1/deletions/*/undo", "POST /v1/deletions", "POST /v1/deletions", "POST /v1/deletions", "POST /v1/deletions/*/erase",
        ])
        let states = Dictionary(grouping: server.deletions, by: \.pages).mapValues { $0.map(\.status) }
        #expect(states == [first.pages: ["undone", "waiting"], second.pages: ["waiting"], third.pages: ["erased"]])
        #expect(try await phone.store.recordings().isEmpty)
    }

    /// The server has the deletion, and the phone never heard so.
    @Test func aDeletionWhoseAnswerWasLostIsStillUndone() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        try await phone.deletions.delete([phone.recordings[0]])
        await phone.backup.run?.value
        let deletion = try #require(try await phone.store.deletions().first)
        #expect(server.deletions.count == 1)
        for table in ["deletion SET server_status", "deletion_server SET after"] { try phone.edit("UPDATE \(table) = NULL") }

        try await phone.deletions.putBack(try #require(phone.deletions.recentlyDeleted.first))
        await backUp(phone)
        #expect(server.deletions.map(\.id) == [deletion.id.uuidString.lowercased()])
        #expect(server.deletions.map(\.status) == ["undone"])
        #expect(server.pages == onServer(saved))
    }

    /// The approved 30 days begin at Delete, on the server and on every other phone.
    @Test func theServerAndAnotherPhoneHearWhenTheDaysThatBeganHereEnd() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server), other = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[1]
        await phone.finishBackup()
        server.isAway = true
        try await phone.deletions.delete([recording])
        await phone.backup.run?.value
        let deadline = try #require(phone.deletions.nextDeadline)
        func isTheSame(_ end: Date?) -> Bool { end.map { abs($0.timeIntervalSince(deadline)) < 5 } == true }
        func pass(_ days: Double) {
            for phone in [phone, other] { phone.ahead.withLock { $0 = days * day } }
            server.ahead = days * day
        }

        pass(29)
        server.isAway = false
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["waiting"])
        #expect(isTheSame(server.deletions.first?.eraseAfter))
        // As if this phone was never opened again.
        await phone.shutDown()
        await backUp(other)
        #expect(isTheSame(other.deletions.nextDeadline))
        try await other.pendantHasCleared(before: 10_000)
        #expect(try await other.store.savedPageIndexes(from: source) == IndexSet(saved.map(\.index)))
        pass(30.1)
        await other.deletions.tidy()
        #expect(try await other.store.savedPageIndexes(from: source) == IndexSet(pages(without: recording.pages).map(\.index)))

        // Put back from a backup, it hears again, and by then the days are over.
        server.restoreFromBeforeDeletions()
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["erased"])
        #expect(try #require(server.deletions.first).eraseAfter < .now + 30.2 * day)
    }

    /// Every device counts what is left by its own clock, and none by what the server's clock reads.
    @Test(arguments: [-2, 2]) func aServerWhoseClockIsWrongMovesTheEndOnNoPhone(hoursAhead: Double) async throws {
        let phone = try await Phone(Array(saved), pairedWith: server), other = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[1]
        for phone in [phone, other] { await phone.finishBackup() }
        server.isAway = true
        try await phone.deletions.delete([recording])
        await phone.backup.run?.value
        let deadline = try #require(phone.deletions.nextDeadline)
        // An hour before the end.
        let passed = 30 * day - 3600
        for phone in [phone, other] { phone.ahead.withLock { $0 = passed } }
        server.ahead = passed + hoursAhead * 3600
        server.isAway = false

        for phone in [phone, other] {
            await backUp(phone)
            try await phone.pendantHasCleared(before: 10_000)
            await phone.backup.run?.value
            let end = try #require(phone.deletions.nextDeadline)
            #expect(abs(end.timeIntervalSince(deadline)) < 5)
            #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(saved.map(\.index)))
        }
        #expect(phone.deletions.nextDeadline == deadline)
        #expect(server.deletionRequests == ["POST /v1/deletions"])
        #expect(server.deletions.map(\.status) == ["waiting"])
    }

    /// The pendant has 30 days to clear its copy, however late the phone hears that the recording's time is up.
    @Test(arguments: [-2, 2], [false, true])
    func thePendantGetsItsWholeWaitWhateverTheServersClockSays(hoursAhead: Double, knewTheEnd: Bool) async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[1]
        await phone.finishBackup()
        func pass(_ days: Double) {
            phone.ahead.withLock { $0 = days * day }
            server.ahead = days * day + hoursAhead * 3600
        }
        pass(0)
        let id = server.deleteElsewhere(recording.pages)
        if knewTheEnd { await backUp(phone) }

        pass(40)
        server.changeElsewhere(id, "erase")
        await backUp(phone)
        #expect(phone.deletions.fate(of: recording.key) == .isOver)
        // With another restore ID, its whole list is read again.
        pass(50)
        server.restore(losing: [])
        await backUp(phone)
        #expect(phone.deletions.recentlyDeleted.isEmpty)

        let end: Double = knewTheEnd ? 60 : 70, minute = 60 / day
        pass(end - minute)
        await phone.deletions.tidy()
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(saved.map(\.index)))
        #expect(try await phone.store.recordings().count == 2)
        pass(end + minute)
        await phone.deletions.tidy()
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: recording.pages).map(\.index)))
    }

    /// It counts from when it heard, and again after a restore, so at the end of the days the phone tells it.
    @Test func aServerThatDoesNotReadTheTimeLeftErasesAtTheEndOfTheDaysToo() async throws {
        server.readsTimeLeft = false
        let phone = try await Phone(Array(saved), pairedWith: server)
        let recording = phone.recordings[1]
        await phone.finishBackup()
        server.isAway = true
        try await phone.deletions.delete([recording])
        let deadline = try #require(phone.deletions.nextDeadline)
        try await phone.pendantHasCleared(before: 10_000)

        // Nothing but the end of the time starts a request.
        func pass(_ days: Double) async {
            phone.ahead.withLock { $0 = days * day }
            server.ahead = days * day
            await phone.deletions.timeIsUp()
            await phone.backup.run?.value
        }
        await pass(29)
        server.isAway = false
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["waiting"])
        #expect(try #require(server.deletions.first).eraseAfter > deadline + 28 * day)
        #expect(phone.deletions.nextDeadline == deadline)
        server.restoreFromBeforeDeletions()
        await pass(29.9)
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["waiting"])
        #expect(phone.deletions.nextDeadline == deadline)
        #expect(!phone.deletions.isWaitingForServer)

        await pass(30.1)
        #expect(server.deletions.map(\.status) == ["erased"])
        #expect(!phone.deletions.isWaitingForServer)
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: recording.pages).map(\.index)))
    }

    @Test func aServerThatHearsAfterTheDaysAreOverErasesAtOnce() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        await phone.finishBackup()
        server.isAway = true
        try await phone.deletions.delete([phone.recordings[1]])
        phone.ahead.withLock { $0 = 45 * day }
        server.ahead = 45 * day
        server.isAway = false
        await phone.backup.start().value
        #expect(server.deletionRequests == ["POST /v1/deletions", "POST /v1/deletions/*/erase"])
        #expect(server.deletions.map(\.status) == ["erased"])
    }

    @Test func aServerWithoutDeletingStillBacksUpTheRest() async throws {
        server.http.answer("GET /v1/deletions", .json(404, Data(#"{"error":{"code":"not_found","message":"No such page."}}"#.utf8)))
        let phone = try await Phone(Array(saved), pairedWith: server, firstRetry: .milliseconds(1))
        let recording = phone.recordings[1]
        try await phone.deletions.delete([recording])
        await backUp(phone)
        #expect(phone.deletions.serverIsTooOld && phone.deletions.isWaitingForServer)
        #expect(phone.backup.retry == nil)
        #expect(server.pages == onServer(pages(without: recording.pages)))
        #expect(try await phone.store.recordings().count == 2)
    }

    /// The pages are the only other copy, so a list the server can't give doesn't hold them up.
    @Test func aServerThatCannotListDeletionsStillGetsThePagesAndIsAskedAgain() async throws {
        server.http.answer("GET /v1/deletions", .json(500, Data("Internal Server Error".utf8)))
        let phone = try await Phone(Array(saved), pairedWith: server)
        try await phone.deletions.delete([phone.recordings[1]])
        await backUp(phone)
        #expect(server.pages == onServer(pages(without: phone.recordings[1].pages)))
        #expect(phone.deletions.isWaitingForServer && !phone.deletions.serverIsTooOld)
        #expect(phone.backup.retry != nil)
    }

    // MARK: Deleted elsewhere

    @Test func deletionsUndosAndErasuresFromElsewhereAreFollowed() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        await phone.finishBackup()
        var changes = 0
        phone.deletions.listChanged = { changes += 1 }
        let ids = phone.recordings.map { server.deleteElsewhere($0.pages) }
        await backUp(phone)
        #expect(try await phone.store.recordings().isEmpty)
        #expect(phone.deletions.recentlyDeleted.count == 3)
        // The list comes in two parts, and each hides something.
        #expect(changes == 2)
        #expect(server.deletionRequests.isEmpty)

        server.changeElsewhere(ids[0], "undo")
        server.changeElsewhere(ids[2], "erase")
        await backUp(phone)
        #expect(try await phone.store.recordings() == [phone.recordings[0]])
        #expect(phone.deletions.recentlyDeleted.map(\.startedAt) == [phone.recordings[1].startedAt])
        #expect(phone.deletions.waitingForPendant == 1)
        try await phone.pendantHasCleared(before: 10_000)
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: phone.recordings[2].pages).map(\.index)))
        #expect(server.deletionRequests.isEmpty)
    }

    /// A reminder's link can lead to a recording that only another phone has.
    @Test func whatBecameOfARecordingIsSaidAsFarAsThisPhoneKnows() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server), elsewhere = 5000...5010
        await phone.finishBackup()
        let here = phone.recordings[1]
        func fates() async -> [Deletions.Fate?] {
            await backUp(phone)
            return [here.key, .init(pendantId: source.deviceID, storageInstance: source.storageInstance, firstPage: 5000)].map(phone.deletions.fate)
        }
        #expect(await fates() == [nil, nil])
        let ids = [here.pages, elsewhere].map { server.deleteElsewhere($0) }
        #expect(await fates() == [.canBePutBack, .isNotHere])
        server.changeElsewhere(ids[0], "undo")
        server.changeElsewhere(ids[1], "erase")
        #expect(await fates() == [nil, .isOver])
    }

    /// The list comes in parts, and the link drops after the first.
    @Test func whatWasHeardBeforeTheLinkDroppedIsHiddenAtOnce() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        await phone.finishBackup()
        var shown = phone.recordings
        phone.deletions.listChanged = { shown = (try? await phone.store.recordings()) ?? [] }
        for recording in phone.recordings { _ = server.deleteElsewhere(recording.pages) }
        server.listsLeft = 1
        await backUp(phone)
        #expect(shown == [phone.recordings[2]])
        #expect(phone.deletions.recentlyDeleted.count == 2)

        server.listsLeft = nil
        await backUp(phone)
        #expect(shown.isEmpty)
        #expect(phone.deletions.recentlyDeleted.count == 3)
    }

    /// It is hidden before the app asks for the rest, which can take long to come.
    @Test func whatWasHeardIsHiddenWhileTheRestIsOnItsWay() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        await phone.finishBackup()
        var shownAtEachAnswer: [Int] = []
        phone.deletions.listChanged = { [server] in
            shownAtEachAnswer.append(server.http.requests.count { $0.line == "GET /v1/deletions" })
        }
        let asked = server.http.requests.count { $0.line == "GET /v1/deletions" }
        for recording in phone.recordings { _ = server.deleteElsewhere(recording.pages) }
        await backUp(phone)
        #expect(shownAtEachAnswer == [asked + 1, asked + 2])
    }

    /// The server erased it for another phone while this one, away, put it back. It may be the only copy left.
    @Test func whatWasPutBackHereStaysWhenTheServerHasErasedIt() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        try await phone.deletions.delete([phone.recordings[0]])
        await backUp(phone)
        server.isAway = true
        try await phone.deletions.putBack(try #require(phone.deletions.recentlyDeleted.first))
        await phone.backup.run?.value
        server.changeElsewhere(server.deletions[0].id, "erase")
        server.isAway = false
        await backUp(phone)
        phone.ahead.withLock { $0 = 400 * day }
        try await phone.pendantHasCleared(before: 10_000)

        #expect(try await phone.store.recordings() == phone.recordings)
        #expect(phone.backup.state(of: phone.recordings[0]) != .backedUp)
        #expect(!phone.deletions.isWaitingForServer)
    }

    /// A server put back from a backup from before knows of no deletion and has the recordings again.
    @Test func aServerRestoredFromAnOlderBackupIsToldAgain() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        await phone.finishBackup()
        try await phone.deletions.delete([phone.recordings[0]])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        try await phone.pendantHasCleared(before: 10_000)
        try await phone.deletions.delete([phone.recordings[1]])
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["erased", "waiting"])

        server.restoreFromBeforeDeletions()
        #expect(server.pages == onServer(saved))
        await backUp(phone)
        #expect(server.deletions.map(\.status) == ["erased", "waiting"])
        #expect(server.pages == onServer(pages(without: phone.recordings[0].pages)).filter { !phone.recordings[1].pages.contains($0.key.index) })
        #expect(isBackedUp(phone.status))
    }

    // MARK: Without a server, and time

    @Test func withoutAServerARecordingIsErasedThirtyDaysAfterItWasDeleted() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        let recording = phone.recordings[1]
        try await phone.deletions.delete([recording])
        try await phone.pendantHasCleared(before: 10_000)
        phone.ahead.withLock { $0 = 29.9 * day }
        await phone.deletions.tidy()
        #expect(phone.deletions.recentlyDeleted.count == 1)
        #expect(try await phone.store.savedPageIndexes(from: source).count == saved.count)

        phone.ahead.withLock { $0 = 30.1 * day }
        await phone.deletions.tidy()
        #expect(phone.deletions.recentlyDeleted.isEmpty)
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: recording.pages).map(\.index)))
        #expect(!phone.deletions.isWaitingForServer)
        #expect(server.http.requests.isEmpty)
    }

    /// The page with "Put back" can be open when the time ends.
    @Test func puttingBackTooLateSaysSoAndTakesTheRecordingOffTheList() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        try await phone.deletions.delete([phone.recordings[1]])
        let shown = try #require(phone.deletions.recentlyDeleted.first)
        #expect(phone.deletions.nextDeadline == shown.eraseAfter)
        phone.ahead.withLock { $0 = 30.1 * day }
        await #expect(throws: PageStore.TooLate.self) { try await phone.deletions.putBack(shown) }
        #expect(phone.deletions.recentlyDeleted.isEmpty && phone.deletions.nextDeadline == nil)
        #expect(try await phone.store.recordings().count == 2)
    }

    // MARK: Everything made from it

    /// A crash can leave a request's file behind that no upload knows of, and nothing says what is in it.
    @Test func filesOfUploadsThatNeverBeganAreRemovedBeforeAnythingCountsAsErased() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server, handsOver: true)
        server.isAway = true
        let left = phone.uploadsFolder.appending(path: "\(UUID().uuidString).json")
        try FileManager.default.createDirectory(at: phone.uploadsFolder, withIntermediateDirectories: true)
        try Data("pages".utf8).write(to: left)
        func allowRemoving(_ isAllowed: Bool) throws {
            try FileManager.default.setAttributes([.posixPermissions: isAllowed ? 0o700 : 0o500], ofItemAtPath: phone.uploadsFolder.path)
        }
        try allowRemoving(false)
        try await phone.deletions.delete([phone.recordings[1]])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        try await phone.pendantHasCleared(before: 10_000)
        #expect(FileManager.default.fileExists(atPath: left.path))
        #expect(try await phone.store.deletions().map(\.erasedAt) == [nil])

        try allowRemoving(true)
        await phone.deletions.tidy()
        #expect(!FileManager.default.fileExists(atPath: left.path))
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
    }

    /// The server's answer comes in while the words of another recording are being removed.
    @Test(.needsUnlockedScreen) func aDeletionThatArrivesDuringErasingIsCleanedBeforeItCountsAsErased() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        try await keep(phone, from: "one")
        try await phone.pendantHasCleared(before: 10_000)
        try await phone.deletions.delete([phone.recordings[0]])
        let goOn = DispatchSemaphore(value: 0)
        let holding = Task { await phone.cache.hold(until: goOn) }
        let erasing = Task { try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first)) }
        await phone.wait { phone.deletions.recentlyDeleted.isEmpty }
        // Until erasing waits for the cache.
        try await Task.sleep(for: .milliseconds(100))
        let late = phone.recordings[1]
        try await phone.store.agree(with: "server")
        // Due since before erasing began, so only its absence from what was cleaned holds it back.
        try await phone.store.follow([Deletion(
            source: source, pages: late.pages, askedAt: .now - 31 * day, eraseAfter: .now - day, serverStatus: .erased
        )], from: "server")
        goOn.signal()
        await holding.value
        try await erasing.value
        #expect(try await phone.store.deletions().filter { $0.erasedAt != nil }.map(\.pages) == [phone.recordings[0].pages])
        #expect(await phone.cache.entry(for: late.key, from: "one") != nil)

        await phone.deletions.tidy()
        #expect(await phone.cache.entry(for: late.key, from: "one") == nil)
        #expect(!(try phone.holds(Data("Title of page \(late.pages.lowerBound).".utf8))))
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
    }

    /// What is left of a recording can keep its first page, by which its title is found. Versions before this
    /// one saved a title without the last page it is about.
    @Test(.needsUnlockedScreen, arguments: [false, true])
    func theTitleOfADeletedPartIsNotShownForTheRest(savedBefore: Bool) async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        let (whole, other) = (phone.recordings[1], phone.recordings[0])
        try await keep(phone, from: "server-1")
        if savedBefore {
            let titles: [Any] = phone.recordings.flatMap { recording -> [Any] in
                let key: [String: Any] = ["pendantId": 81, "storageInstance": 7, "firstPage": recording.pages.lowerBound]
                return [key, "Title of page \(recording.pages.lowerBound)."]
            }
            let file = phone.folder.appending(path: "Transcripts/server-server%2D1/overview.json")
            #expect(FileManager.default.fileExists(atPath: file.path))
            try JSONSerialization.data(withJSONObject: ["titles": titles, "recaps": []]).write(to: file)
        }
        let summaries = RecordingSummaries(cache: phone.cache, pause: .seconds(3600))
        let following = Task { await summaries.follow(phone.connection) }
        defer { following.cancel() }
        await phone.wait { summaries.title(of: whole.key) != nil }
        let part = DeletedPages([Deletion(source: source, pages: whole.pages.upperBound - 3...whole.pages.upperBound, askedAt: .now)])
        #expect(summaries.title(of: whole.key, without: part) == nil)
        #expect(summaries.title(of: other.key, without: part) == "Title of page \(other.pages.lowerBound).")

        try await phone.cache.erase(part)
        #expect(!(try phone.holds(Data("Title of page \(whole.pages.lowerBound).".utf8))))
        #expect(try phone.holds(Data("Title of page \(other.pages.lowerBound).".utf8)))
    }

    /// The transcripts, titles and recaps of the API's examples, as if they were about this phone's recordings.
    private func keep(_ phone: Phone, from serverID: String) async throws {
        for recording in phone.recordings {
            let answer = try JSONDecoder.server.decode(TranscriptAnswer.self, from: example("transcript"))
            try await phone.cache.save(.init(serverID: serverID, lastPage: recording.pages.upperBound, transcript: answer.transcript), for: recording.key)
        }
        let recaps = try phone.recordings.map { recording in
            let text = String(decoding: try example("recaps"), as: UTF8.self)
                .replacing("17293822569102707538", with: "81").replacing("1733774400123", with: "7")
                .replacing(#""first_page": 100"#, with: #""first_page": \#(recording.pages.lowerBound)"#)
                .replacing(#""last_page": 108"#, with: #""last_page": \#(recording.pages.upperBound)"#)
                .replacing("You made one short", with: "Recap of page \(recording.pages.lowerBound),")
            return try #require(try JSONDecoder.server.decode(RecapsAnswer.self, from: Data(text.utf8)).recaps.first)
        }
        let titles = Dictionary(uniqueKeysWithValues: phone.recordings.map {
            ($0.key, RecordingSummaries.Title("Title of page \($0.pages.lowerBound).", lastPage: $0.pages.upperBound))
        })
        try await phone.cache.save(.init(titles: titles, recaps: recaps), from: serverID)
    }

    @Test(.needsUnlockedScreen) func theWordsOfAnErasedRecordingAreGoneFromEveryFileAndAllOthersStay() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        let (erased, others) = (phone.recordings[1], [phone.recordings[0], phone.recordings[2]])
        for server in ["one", "two"] { try await keep(phone, from: server) }
        func words(_ recording: Recording) -> [Data] {
            ["Title of page \(recording.pages.lowerBound).", "Recap of page \(recording.pages.lowerBound),"].map { Data($0.utf8) }
        }
        try await phone.deletions.delete([erased])
        // It can still be put back.
        #expect(try words(erased).allSatisfy(phone.holds))

        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        #expect(!(try words(erased).contains(where: phone.holds)))
        for server in ["one", "two"] {
            #expect(await phone.cache.entry(for: erased.key, from: server) == nil)
            for other in others { #expect(await phone.cache.entry(for: other.key, from: server) != nil) }
        }
        for other in others { #expect(try words(other).allSatisfy(phone.holds)) }
        // The pages still wait for the pendant.
        #expect(phone.deletions.waitingForPendant == 1)
    }

    /// How a temporary copy of a recording can be in use when it is deleted.
    enum CopyInUse: CaseIterable { case openingIt, openToBeHeard, makingFilesToShare, offeredToShare, notRemovable }

    @Test(arguments: CopyInUse.allCases) func aTemporaryCopyInUseHoldsUpErasingUntilItIsGone(use: CopyInUse) async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        try await phone.pendantHasCleared(before: 10_000)
        let (erased, other) = (phone.recordings[2], phone.recordings[0])
        let sharing = RecordingSharing(
            connection: phone.connection, cache: phone.cache, hidden: { phone.deletions.hidden }, copies: phone.copies
        )
        func share(_ recording: Recording) async throws -> SharedFiles {
            try await sharing.files(for: [recording]) { try await phone.store.opusPackets(in: $0) }
        }
        let unrelated = try await share(other)
        func copies() -> Int { ["Sound", "Shared"].reduce(0) { $0 + files(in: phone.folder.appending(path: $1)) } }
        func isErased() async throws -> Bool { try await phone.store.deletions().allSatisfy { $0.erasedAt != nil } }
        func erase() async throws {
            try await phone.deletions.delete([erased])
            try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        }

        switch use {
        case .openingIt, .makingFilesToShare:
            let (started, start) = AsyncStream<Void>.makeStream(), (going, goOn) = AsyncStream<Void>.makeStream()
            func packets(_ recording: Recording) async throws -> [Data] {
                let packets = try await phone.store.opusPackets(in: recording)
                start.finish()
                for await _ in going {}
                return packets
            }
            let work = Task {
                if use == .openingIt { return phone.copies.remove(try await phone.copies.sound(of: erased, packets: packets) { $0 }) }
                await #expect(throws: RecordingSharing.Deleted.self) { try await sharing.files(for: [erased], packets: packets) }
            }
            for await _ in started {}
            try await erase()
            #expect(!(try await isErased()))
            goOn.finish()
            try await work.value
        case .openToBeHeard:
            let sound = try await phone.copies.sound(of: erased, packets: { try await phone.store.opusPackets(in: $0) }) { $0 }
            try await erase()
            #expect(!(try await isErased()))
            // The pendant has cleared it, so another sync changes nothing.
            #expect(phone.deletions.waitingForPendant == 0 && phone.deletions.notErasedYet == 1)
            phone.copies.remove(sound)
            await phone.wait { phone.deletions.notErasedYet == 0 }
        case .offeredToShare:
            let offered = try await share(erased)
            try await erase()
            #expect(!offered.canBeShared(without: phone.deletions.hidden))
            #expect(!(try await isErased()))
            offered.remove()
        case .notRemovable:
            let offered = try await share(erased), folder = phone.folder.appending(path: "Shared").path
            try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: folder)
            offered.remove()
            try await erase()
            #expect(!(try await isErased()))
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder)
            await phone.deletions.tidy()
        }
        // The app goes on by itself once the copy is gone.
        while !(try await isErased()) { try await Task.sleep(for: .milliseconds(5)) }
        #expect(try await phone.store.savedPageIndexes(from: source) == IndexSet(pages(without: erased.pages).map(\.index)))
        #expect(copies() == 1)
        #expect(unrelated.canBeShared(without: phone.deletions.hidden))
        #expect(unrelated.urls.allSatisfy { FileManager.default.fileExists(atPath: $0.path) })
        // A screen can still have the recording for a moment.
        await #expect(throws: TemporaryCopies.Erased.self) { try await phone.copies.sound(of: erased, packets: { _ in [] }) { $0 } }
        await #expect(throws: TemporaryCopies.Erased.self) { try await share(erased) }
        #expect(copies() == 1)
    }

    /// How many files are in it, at any depth.
    private func files(in folder: URL) -> Int {
        let found = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: nil)?.compactMap { $0 as? URL } ?? []
        return found.count { !$0.hasDirectoryPath }
    }

    /// The app ended while it had them, and could not remove them when it started again.
    @Test func aTemporaryCopyThatNobodyKnowsOfIsRemovedBeforeAnythingCountsAsErased() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil), left = Data(UUID().uuidString.utf8)
        for folder in ["Sound", "Shared/one"] {
            let folder = phone.folder.appending(path: folder)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try left.write(to: folder.appending(path: "left.caf"))
        }
        try await phone.pendantHasCleared(before: 10_000)
        try await phone.deletions.delete([phone.recordings[1]])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        #expect(!(try phone.holds(left)))
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
    }

    /// The version before this one wrote the sound of an open recording beside where it goes now.
    @Test func soundThatTheVersionBeforeLeftHoldsUpErasingUntilItIsRemoved() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil), old = phone.folder.appending(path: "\(UUID().uuidString).caf")
        try Data("sound".utf8).write(to: old)
        try FileManager.default.setAttributes([.immutable: true], ofItemAtPath: old.path)
        phone.copies.removeAll()
        try await phone.pendantHasCleared(before: 10_000)
        try await phone.deletions.delete([phone.recordings[1]])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        #expect(FileManager.default.fileExists(atPath: old.path))
        #expect(try await phone.store.deletions().map(\.erasedAt) == [nil])
        #expect(phone.deletions.notErasedYet == 1)

        try FileManager.default.setAttributes([.immutable: false], ofItemAtPath: old.path)
        await phone.deletions.tidy()
        #expect(!FileManager.default.fileExists(atPath: old.path))
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
        #expect(phone.deletions.notErasedYet == 0)
    }

    /// A player can refuse a file, and nobody holds that file then.
    @Test func soundThatCouldNotBeOpenedDoesNotHoldUpErasing() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil), recording = phone.recordings[1]
        try await phone.pendantHasCleared(before: 10_000)
        var written: URL?
        await #expect(throws: CocoaError.self) {
            try await phone.copies.sound(of: recording, packets: { try await phone.store.opusPackets(in: $0) }) { file in
                #expect(FileManager.default.fileExists(atPath: file.path))
                written = file
                throw CocoaError(.fileReadCorruptFile)
            }
        }
        #expect(!FileManager.default.fileExists(atPath: try #require(written).path))
        try await phone.deletions.delete([recording])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        #expect(try await phone.store.deletions().allSatisfy { $0.erasedAt != nil })
    }

    /// An answer that was on its way when the recording was erased.
    @Test(.needsUnlockedScreen) func erasedWordsThatArriveLateAreNotKept() async throws {
        let phone = try await Phone(Array(saved), pairedWith: nil)
        let erased = phone.recordings[1]
        try await phone.deletions.delete([erased])
        try await phone.deletions.deleteNow(try #require(phone.deletions.recentlyDeleted.first))
        let reopened = try await phone.reopened()
        await reopened.deletions.tidy()
        for phone in [phone, reopened] {
            try await keep(phone, from: "one")
            #expect(await phone.cache.entry(for: erased.key, from: "one") == nil)
            #expect(await phone.cache.entry(for: phone.recordings[0].key, from: "one") != nil)
            #expect(!(try phone.holds(Data("Title of page \(erased.pages.lowerBound).".utf8))))
        }
    }

    /// A recap tells of the day's other recordings too, so it waits until the server has written it again.
    @Test(.needsUnlockedScreen) func aRecapWrittenFromADeletedRecordingIsHiddenAtOnce() async throws {
        let phone = try await Phone(Array(saved), pairedWith: server)
        try await keep(phone, from: "server-1")
        let summaries = RecordingSummaries(cache: phone.cache, pause: .seconds(3600))
        let following = Task { await summaries.follow(phone.connection) }
        defer { following.cancel() }
        let keys = phone.recordings.map(\.key)
        await phone.wait { summaries.title(of: keys[0]) != nil }
        #expect(Set(summaries.recaps(for: keys, without: phone.deletions.hidden).keys) == Set(keys))
        try await phone.deletions.delete([phone.recordings[1]])
        #expect(Set(summaries.recaps(for: keys, without: phone.deletions.hidden).keys) == [keys[0], keys[2]])
    }
}
