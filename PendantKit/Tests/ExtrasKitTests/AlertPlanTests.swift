@testable import ExtrasKit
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
        // Told at 32 hours and 10 minutes, so again a day after that.
        let sameDay = plan.follow(news(full: 83, sync: finished), isLocked: false, at: Self.hours(34))
        #expect(told(sameDay) == ["Pendant storage is nearly full": Self.hours(56) + 600])
    }

    /// What nobody was told about must not silence the first alert, and turning one off and on must not repeat it.
    @Test mutating func onlyAStorageAlertThatWasShownKeepsTheNextOneBackForADay() {
        plan.turn(.storageNearlyFull, on: false, at: Self.nine)
        #expect(plan.follow(news(full: 90, sync: finished), isLocked: false, at: Self.nine).isEmpty)
        _ = plan.follow(news(full: 2, sync: finished), isLocked: false, at: Self.hours(1))
        plan.turn(.storageNearlyFull, on: true, at: Self.hours(2))
        let first = plan.follow(news(full: 90, sync: finished), isLocked: false, at: Self.hours(3))
        #expect(told(first) == ["Pendant storage is nearly full": Self.hours(3) + 600])

        plan.turn(.storageNearlyFull, on: false, at: Self.hours(4))
        #expect(plan.follow(news(full: 90, sync: finished), isLocked: false, at: Self.hours(4)) == [.remove(.storageNearlyFull)])
        plan.turn(.storageNearlyFull, on: true, at: Self.hours(5))
        let second = plan.follow(news(full: 90, sync: finished), isLocked: false, at: Self.hours(5))
        #expect(told(second) == ["Pendant storage is nearly full": Self.hours(27) + 600])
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
        // The app's history still has the last pendant's syncs, a day after which the new one has missed nothing.
        #expect(plan.follow(news(lastSync: Self.nine), isLocked: false, at: Self.hours(30)).isEmpty)
        #expect(plan.lastSync == nil)
        let first = plan.follow(news(lastSync: Self.hours(31)), isLocked: false, at: Self.hours(31))
        #expect(told(first) == ["No sync for a day": Self.hours(55)])
    }

    /// The widget shows it too. The pendant having nothing new counts as a sync, and only the app that heard so knows.
    @Test mutating func theLastSyncOutlivesTheLaunchThatKnewOfIt() throws {
        _ = plan.follow(news(lastSync: Self.hours(5)), isLocked: false, at: Self.hours(5))
        var next = try JSONDecoder().decode(AlertPlan.self, from: JSONEncoder().encode(plan))
        #expect(next.follow(news(lastSync: Self.nine), isLocked: false, at: Self.hours(6)).isEmpty)
        #expect(next.lastSync == Self.hours(5))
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

    /// "Backup failing" is a day without one confirmed, whatever else the app hears of in between. In the background
    /// some recordings are confirmed while others go on waiting.
    @Test(arguments: [BackupStatus.waiting(recordings: 39, for: nil), .backingUp(done: 1, total: 40, progress: 0.02)])
    mutating func theDayStartsOverWhenTheServerConfirmsSomething(status: BackupStatus) {
        _ = plan.follow(news(backup: .waiting(recordings: 40, for: nil), lastBackup: Self.nine), isLocked: false, at: Self.hours(1))
        let confirmed = news(backup: status, lastBackup: Self.hours(22))
        #expect(told(plan.follow(confirmed, isLocked: false, at: Self.hours(23))) == ["No backup for a day": Self.hours(46)])
        // The pendant's news comes with the same confirmation, not with another one.
        #expect(plan.follow(confirmed, isLocked: false, at: Self.hours(40)).isEmpty)
    }

    /// The last backup can be days old by the time there is something new to back up.
    @Test mutating func aRecordingThatStartsToWaitGetsADayOfItsOwn() {
        _ = plan.follow(news(backup: .backedUp(at: Self.nine), lastBackup: Self.nine), isLocked: false, at: Self.nine)
        let steps = plan.follow(news(backup: .waiting(recordings: 1, for: nil), lastBackup: Self.nine), isLocked: false, at: Self.hours(50))
        #expect(told(steps) == ["No backup for a day": Self.hours(74)])
    }

    /// The switch promises this alert "when … your server refuses this iPhone", which needs nothing left to back up.
    @Test(arguments: [BackupStatus.waiting(recordings: 1, for: nil), .backedUp(at: Self.nine), nil])
    mutating func aServerThatRefusesThisIPhoneIsToldAtOnce(status: BackupStatus?) throws {
        let pairing = try Self.pairing()
        _ = plan.follow(news(backup: status, server: .paired(pairing)), isLocked: false, at: Self.nine)
        let steps = plan.follow(news(backup: status, server: .refused(pairing)), isLocked: false, at: Self.hours(2))
        #expect(told(steps) == ["Your server refuses this iPhone": Self.hours(2)])
        // As after a restart, until the iPhone's passcode was typed.
        #expect(plan.follow(news(server: .unreadable), isLocked: false, at: Self.hours(3)).isEmpty)

        var disconnected = plan, connectedAgain = plan
        #expect(disconnected.follow(news(server: .notPaired), isLocked: false, at: Self.hours(4)) == [.remove(.backupFailing)])
        let done = news(backup: .backedUp(at: Self.hours(4)), server: .paired(pairing))
        #expect(connectedAgain.follow(done, isLocked: false, at: Self.hours(4)) == [.remove(.backupFailing)])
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

    /// iOS can turn an alert down, as while notifications are off for the app, and it is due again with the next news.
    @Test mutating func anAlertThatIOSDidNotTakeIsToldAgainAndOneItTookIsNot() {
        let full = news(full: 90, sync: finished)
        #expect(plan.follow(full, isLocked: false, at: Self.nine, isTaken: false).count == 1)
        #expect(told(plan.follow(full, isLocked: false, at: Self.hours(3))) == ["Pendant storage is nearly full": Self.minutes(10)])
        #expect(plan.follow(full, isLocked: false, at: Self.hours(4)).isEmpty)
    }

    /// The app can end between telling iOS and noting it, either way round.
    @Test mutating func theNextLaunchGoesByWhatIOSHolds() {
        let quiet = news(lastSync: Self.nine)
        let due = AlertRules.Due(at: Self.hours(24), words: .noSync)
        var unnoted = plan
        unnoted.compare(with: [.noSync: due], at: Self.hours(1))
        #expect(unnoted.follow(quiet, isLocked: false, at: Self.hours(1)).isEmpty)

        _ = plan.follow(quiet, isLocked: false, at: Self.nine)
        var lost = plan, dismissed = plan
        lost.compare(with: [:], at: Self.hours(1))
        #expect(told(lost.follow(quiet, isLocked: false, at: Self.hours(1))) == ["No sync for a day": Self.hours(24)])
        // Its time has passed, so it was shown, and the person has cleared it away.
        dismissed.compare(with: [:], at: Self.hours(25))
        #expect(dismissed.follow(quiet, isLocked: false, at: Self.hours(25)).isEmpty)
    }

    @Test mutating func behindTheLockAnAlertSaysNothingOfWhatItIsAbout() throws {
        let all = try news(full: 90, sync: finished, lastSync: Self.nine, server: .refused(Self.pairing()))
        let bodies = plan.follow(all, isLocked: true, at: Self.nine).compactMap { step in
            if case .schedule(_, let words, _) = step { [words.title, words.body] } else { nil }
        }
        #expect(bodies == Array(repeating: [nil, "Something needs you. Unlock Wordfob to see it in Settings."], count: 3))
    }

    @Test mutating func turningTheLockOnRewordsWhatWaitsAndRemovesWhatWasShown() throws {
        let quiet = try news(lastSync: Self.nine, server: .refused(Self.pairing()))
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

    private static func pairing() throws -> ServerConnection.Pairing {
        try JSONDecoder().decode(ServerConnection.Pairing.self, from: Data("""
        {"address": "https://home.example", "server": {"id": "a", "name": "Home", "restoreId": "b", "version": "1.0.0"},
         "device": {"id": "c", "name": "iPhone"}, "owner": {"id": "d", "name": "Owner"}}
        """.utf8))
    }

    private func news(
        full percent: Int? = nil, sync: PendantSnapshot.Sync = .idle, lastSync: Date? = nil, backup: BackupStatus? = nil,
        lastBackup: Date? = nil, server: ServerConnection.State = .unreadable
    ) -> AlertNews {
        var pendant = PendantSnapshot()
        pendant.link = .connected
        pendant.sync = sync
        pendant.storage = percent.map {
            PendantStatus.Storage(oldestPage: 0, newestPage: $0 * 10 - 1, freePages: 1000 - $0 * 10, totalPages: 1000)
        }
        return AlertNews(
            pendant: pendant, lastSync: lastSync, hasPendant: true, backup: backup, lastBackup: lastBackup, server: server
        )
    }

    /// When each notification comes, by the first thing it says.
    private func told(_ steps: [AlertPlan.Step]) -> [String: Date] {
        var times: [String: Date] = [:]
        for case .schedule(_, let words, let time) in steps { times[words.title ?? words.body] = time }
        return times
    }
}

private extension AlertPlan {
    enum Step: Equatable {
        case remove(AppAlert)
        case schedule(AppAlert, AlertWords, at: Date)
    }

    /// What the app does with each piece of news, and what iOS gets to hear of it.
    mutating func follow(_ news: AlertNews, isLocked: Bool, at now: Date, isTaken: Bool = true) -> [Step] {
        hear(news, at: now)
        var steps: [Step] = []
        for alert in AppAlert.allCases {
            guard let change = change(to: alert, isLocked: isLocked, at: now) else { continue }
            if change.removes { steps.append(.remove(alert)) }
            if let due = change.schedules { steps.append(.schedule(alert, due.words, at: due.at)) }
            made(change, to: alert, isTaken: isTaken)
        }
        return steps
    }
}

/// The approved plan's four things are "each switchable", so a choice that can't be read is never taken for a yes.
struct ExtrasSettingsTests {
    private let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
    private var url: URL { folder.appending(path: "extras.json") }

    init() throws { try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }

    @Test func onlyANewAppStartsWithShortcutsAndTheWidgetOn() throws {
        let file = ExtrasSettingsFile(folder: folder)
        let first = try file.read()
        #expect(first.shortcutsAreOn && first.widgetIsOn)
        #expect(!AppAlert.allCases.contains { first.alerts.isOn($0) })

        var chosen = first
        chosen.shortcutsAreOn = false
        chosen.widgetIsOn = false
        try file.write(chosen)
        #expect(try file.read() == chosen)

        // The disk was full, say, and only half of it was written.
        try Data(contentsOf: url).prefix(40).write(to: url)
        let damaged = try file.read()
        #expect(!damaged.shortcutsAreOn && !damaged.widgetIsOn)
    }

    @Test func aFileThatCannotBeOpenedIsNotTakenForNone() throws {
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        #expect(throws: (any Error).self) { try ExtrasSettingsFile(folder: folder).read() }
    }
}
