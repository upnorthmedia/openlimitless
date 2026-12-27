import ExtrasKit
import Foundation
@testable import PendantKit
import ServerKit
import Testing

/// The approved plan's alerts: pendant storage nearly full, no sync for a day, backup failing. While the lock
/// is on, "nothing shows before unlock, including notifications' contents".
struct AlertPlanTests {
    private static let nine = Date(timeIntervalSince1970: 1_790_000_000)
    private static func minutes(_ count: Double) -> Date { nine + count * 60 }
    private static func hours(_ count: Double) -> Date { nine + count * 3600 }

    private var plan = AlertPlan()

    init() {
        for alert in AppAlert.allCases { plan.turn(alert, on: true, at: Self.nine) }
    }

    // MARK: - Storage

    @Test mutating func storageIsToldTenMinutesAfterTheSyncThatLeftItFull() {
        let steps = plan.follow(news(full: 81, sync: finished), isLocked: false, at: Self.nine)
        #expect(told(steps) == ["Pendant storage is nearly full": Self.minutes(10)])
    }

    @Test mutating func aSyncThatMakesRoomTakesTheStorageAlertBack() {
        #expect(plan.follow(news(full: 95, sync: .running(done: 3, total: 90)), isLocked: false, at: Self.nine).isEmpty)
        // The pendant reports freed pages late, so right after the sync it still looks full.
        _ = plan.follow(news(full: 95, sync: finished), isLocked: false, at: Self.minutes(1))
        #expect(plan.follow(news(full: 4, sync: finished), isLocked: false, at: Self.minutes(3)) == [.remove(.storageNearlyFull)])
    }

    @Test mutating func storageIsToldOnceUntilItHadRoomAndNeverTwiceWithinADay() {
        _ = plan.follow(news(full: 81, sync: finished), isLocked: false, at: Self.nine)
        #expect(plan.follow(news(full: 88, sync: finished), isLocked: false, at: Self.hours(30)).isEmpty)
        _ = plan.follow(news(full: 2, sync: finished), isLocked: false, at: Self.hours(31))
        let nextDay = plan.follow(news(full: 83, sync: finished), isLocked: false, at: Self.hours(32))
        #expect(told(nextDay) == ["Pendant storage is nearly full": Self.hours(32) + 600])
        _ = plan.follow(news(full: 2, sync: finished), isLocked: false, at: Self.hours(33))
        // Told at 32 hours and 10 minutes, so again a day after that, and 10 minutes for the sync.
        let sameDay = plan.follow(news(full: 83, sync: finished), isLocked: false, at: Self.hours(34))
        #expect(told(sameDay) == ["Pendant storage is nearly full": Self.hours(56) + 1200])
    }

    // MARK: - Sync

    @Test mutating func eachSyncMovesTheAlertADayOn() {
        #expect(told(plan.follow(news(lastSync: Self.nine), isLocked: false, at: Self.nine)) == ["No sync for a day": Self.hours(24)])
        let later = plan.follow(news(lastSync: Self.hours(5)), isLocked: false, at: Self.hours(5))
        #expect(later.first == .remove(.noSync))
        #expect(told(later) == ["No sync for a day": Self.hours(29)])
        #expect(plan.follow(news(lastSync: Self.hours(5)), isLocked: false, at: Self.hours(40)).isEmpty)
    }

    @Test mutating func withoutAPendantOrASyncThereIsNothingToMiss() {
        #expect(plan.follow(news(), isLocked: false, at: Self.nine).isEmpty)
        _ = plan.follow(news(lastSync: Self.nine), isLocked: false, at: Self.nine)
        var removed = news(lastSync: Self.nine)
        removed.hasPendant = false
        #expect(plan.follow(removed, isLocked: false, at: Self.hours(1)) == [.remove(.noSync)])
    }

    // MARK: - Backup

    @Test mutating func aBackupThatWaitsADayIsTold() {
        let steps = plan.follow(news(backup: .serverNotReachable(recordings: 2)), isLocked: false, at: Self.nine)
        #expect(told(steps) == ["No backup for a day": Self.hours(24)])
        // Another reason, another launch that doesn't know yet, and another try don't start the day over.
        for status in [BackupStatus.waiting(recordings: 3, for: .offline), nil, .backingUp(done: 0, total: 3, progress: 0)] {
            #expect(plan.follow(news(backup: status), isLocked: false, at: Self.hours(20)).isEmpty)
        }
        #expect(plan.follow(news(backup: .backedUp(at: Self.hours(21))), isLocked: false, at: Self.hours(21)) == [.remove(.backupFailing)])
    }

    @Test mutating func aBackupThatMovesIsNotFailing() {
        _ = plan.follow(news(backup: .waiting(recordings: 40, for: nil)), isLocked: false, at: Self.nine)
        let steps = plan.follow(news(backup: .backingUp(done: 1, total: 40, progress: 0.02)), isLocked: false, at: Self.hours(23))
        #expect(told(steps) == ["No backup for a day": Self.hours(47)])
    }

    @Test mutating func aServerThatRefusesThisIPhoneIsToldAtOnce() {
        _ = plan.follow(news(backup: .waiting(recordings: 1, for: nil)), isLocked: false, at: Self.nine)
        let steps = plan.follow(news(backup: .waiting(recordings: 1, for: .server(.deviceRefused))), isLocked: false, at: Self.hours(2))
        #expect(told(steps) == ["Your server refuses this iPhone": Self.hours(2)])
        var disconnected = news()
        disconnected.backup = .noServer
        #expect(plan.follow(disconnected, isLocked: false, at: Self.hours(3)) == [.remove(.backupFailing)])
    }

    // MARK: - Turning them on, launches and the lock

    @Test mutating func anAlertThatIsOffIsTakenBackAndCountsFromWhenItIsOnAgain() {
        let quiet = news(lastSync: Self.nine)
        _ = plan.follow(quiet, isLocked: false, at: Self.nine)
        plan.turn(.noSync, on: false, at: Self.hours(1))
        #expect(plan.follow(quiet, isLocked: false, at: Self.hours(1)) == [.remove(.noSync)])
        plan.turn(.noSync, on: true, at: Self.hours(50))
        #expect(told(plan.follow(quiet, isLocked: false, at: Self.hours(50))) == ["No sync for a day": Self.hours(74)])
    }

    @Test mutating func theNextLaunchGoesOnWhereThisOneStopped() throws {
        let waiting = news(lastSync: Self.nine, backup: .waiting(recordings: 1, for: nil))
        _ = plan.follow(waiting, isLocked: false, at: Self.nine)
        var next = try JSONDecoder().decode(AlertPlan.self, from: JSONEncoder().encode(plan))
        #expect(next.follow(waiting, isLocked: false, at: Self.hours(23)).isEmpty)
        #expect(next.isOn(.noSync))
    }

    @Test mutating func behindTheLockAnAlertSaysNothingOfWhatItIsAbout() {
        let all = news(full: 90, sync: finished, lastSync: Self.nine, backup: .waiting(recordings: 1, for: .server(.deviceRefused)))
        let bodies = plan.follow(all, isLocked: true, at: Self.nine).compactMap { step in
            if case .schedule(_, let words, _) = step { [words.title, words.body] } else { nil }
        }
        #expect(bodies == Array(repeating: [nil, "Something needs you. Unlock Wordfob to see it in Settings."], count: 3))
    }

    @Test mutating func turningTheLockOnRewordsWhatWaitsAndRemovesWhatWasShown() {
        let quiet = news(lastSync: Self.nine, backup: .waiting(recordings: 1, for: .server(.deviceRefused)))
        _ = plan.follow(quiet, isLocked: false, at: Self.nine)
        // The refusal was shown at once, and the missing sync still waits for its day.
        let steps = plan.follow(quiet, isLocked: true, at: Self.hours(1))
        #expect(steps.contains(.remove(.backupFailing)))
        #expect(steps.contains(.remove(.noSync)))
        #expect(steps.count { if case .schedule = $0 { true } else { false } } == 1)
        #expect(told(steps) == ["Something needs you. Unlock Wordfob to see it in Settings.": Self.hours(24)])
    }

    // MARK: - News

    private let finished = PendantSnapshot.Sync.finished(SyncSummary(newPages: 12, missingPages: 0))

    private func news(
        full percent: Int? = nil, sync: PendantSnapshot.Sync = .idle, lastSync: Date? = nil, backup: BackupStatus? = nil
    ) -> AlertNews {
        var pendant = PendantSnapshot()
        pendant.link = .connected
        pendant.sync = sync
        pendant.storage = percent.map {
            PendantStatus.Storage(oldestPage: 0, newestPage: $0 * 10 - 1, freePages: 1000 - $0 * 10, totalPages: 1000)
        }
        return AlertNews(pendant: pendant, lastSync: lastSync, hasPendant: true, backup: backup, hasServer: true)
    }

    /// When each notification comes, by the first thing it says.
    private func told(_ steps: [AlertPlan.Step]) -> [String: Date] {
        var times: [String: Date] = [:]
        for case .schedule(_, let words, let time) in steps { times[words.title ?? words.body] = time }
        return times
    }
}
