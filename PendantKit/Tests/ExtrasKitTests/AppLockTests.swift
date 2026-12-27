@testable import ExtrasKit
import Foundation
import Testing

/// The approved plan's lock: "it must fail closed: the app switcher snapshot is covered, and nothing shows
/// before unlock".
@MainActor @Suite(.timeLimit(.minutes(1))) struct AppLockTests {
    /// Answers when the test says so, as a person in front of a phone does.
    private final class Person: OwnerCheck {
        private(set) var questions: [CheckedContinuation<OwnerAnswer, Never>] = []
        private(set) var asked = 0

        func ask(_ reason: String) async -> OwnerAnswer {
            asked += 1
            return await withCheckedContinuation { questions.append($0) }
        }

        func cancel() {}

        func answers(_ answer: OwnerAnswer) async throws {
            try await isAsked()
            questions.removeFirst().resume(returning: answer)
            await appSettles()
        }

        /// Gives up with the test's time limit, so that a lock that never asks fails it.
        func isAsked() async throws {
            while questions.isEmpty { try await Task.sleep(for: .milliseconds(1)) }
        }

        /// A question or an answer reaches the lock a moment later.
        func appSettles() async {
            for _ in 0..<20 { await Task.yield() }
        }
    }

    private let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
    private let person = Person()

    private func lockedApp() throws -> AppLock {
        try LockSetting(folder: folder).set(true)
        return AppLock(setting: LockSetting(folder: folder), check: person)
    }

    @Test func aStartedAppStaysCoveredUntilItsOwnerAnswers() async throws {
        let lock = try lockedApp()
        #expect(lock.isCovering)
        lock.cameToTheFront()
        #expect(lock.isCovering)
        try await person.answers(.isOwner)
        #expect(!lock.isLocked)
        #expect(!lock.isCovering)
    }

    @Test(arguments: [OwnerAnswer.notRecognized, .canceled, .noPasscode])
    func everythingButAYesLeavesItLocked(answer: OwnerAnswer) async throws {
        let lock = try lockedApp()
        lock.cameToTheFront()
        try await person.answers(answer)
        try #require(lock.isLocked)
        // Face ID's sheet closes and the app is in front again. Asking by itself once more would never end.
        lock.leftTheFront()
        lock.cameToTheFront()
        await person.appSettles()
        #expect(lock.isCovering)
        #expect(person.asked == 1)
        async let again: Void = lock.unlock()
        try await person.answers(.isOwner)
        await again
        #expect(!lock.isCovering)
    }

    @Test func leavingCoversAtOnceAndTheBackgroundLocks() async throws {
        let lock = try lockedApp()
        lock.cameToTheFront()
        try await person.answers(.isOwner)
        // The app switcher, or a call: covered, and there again without a question.
        lock.leftTheFront()
        #expect(lock.isCovering)
        #expect(!lock.isLocked)
        lock.cameToTheFront()
        await person.appSettles()
        #expect(!lock.isCovering)
        #expect(person.asked == 1)
        lock.leftTheFront()
        lock.wentToTheBackground()
        try #require(lock.isLocked)
        lock.cameToTheFront()
        #expect(lock.isCovering)
        try await person.answers(.canceled)
        #expect(person.asked == 2)
    }

    @Test func aLateYesDoesNotOpenALaterLock() async throws {
        let lock = try lockedApp()
        lock.cameToTheFront()
        try await person.isAsked()
        lock.wentToTheBackground()
        try await person.answers(.isOwner)
        #expect(lock.isLocked)
    }

    /// It would be on and open, for whoever picks the iPhone up.
    @Test func aLateYesDoesNotTurnItOnEither() async throws {
        let lock = AppLock(setting: LockSetting(folder: folder), check: person)
        lock.cameToTheFront()
        async let turned: Void = lock.turn(on: true)
        try await person.isAsked()
        lock.wentToTheBackground()
        try await person.answers(.isOwner)
        await turned
        #expect(!lock.isOn)
        #expect(!lock.isAsking)
    }

    @Test func onlyTheOwnerTurnsItOnOrOff() async throws {
        let lock = AppLock(setting: LockSetting(folder: folder), check: person)
        lock.cameToTheFront()
        #expect(!lock.isCovering)
        for (answer, isOn) in [(OwnerAnswer.noPasscode, false), (.isOwner, true)] {
            async let turned: Void = lock.turn(on: true)
            try await person.answers(answer)
            await turned
            try #require(lock.isOn == isOn)
            #expect(LockSetting(folder: folder).isOn == isOn)
        }
        // They have just shown who they are.
        #expect(!lock.isLocked)
        for (answer, isOn) in [(OwnerAnswer.canceled, true), (.isOwner, false)] {
            async let turned: Void = lock.turn(on: false)
            try await person.answers(answer)
            await turned
            try #require(lock.isOn == isOn)
            #expect(LockSetting(folder: folder).isOn == isOn)
        }
    }

    /// After a restart an iPhone starts the app before its files can be read.
    @Test func aSettingThatCannotBeReadCountsAsOn() throws {
        try LockSetting(folder: folder).set(true)
        let file = folder.appending(path: "locked").path()
        #expect(chmod(file, 0) == 0)
        #expect(LockSetting(folder: folder).isOn)
        #expect(chmod(folder.path(), 0) == 0)
        defer { chmod(folder.path(), 0o700) }
        #expect(LockSetting(folder: folder).isOn)
    }
}
