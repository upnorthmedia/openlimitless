@testable import ExtrasKit
import Foundation
@testable import PendantKit
import ServerKit
import Testing
import WidgetSupport

/// The approved plan's widget: "pendant battery, last sync and backup state", and nothing of it before unlock.
struct WidgetNewsTests {
    private let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
    private let nine = Date(timeIntervalSince1970: 1_790_000_000)

    init() throws { try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }

    private func news(battery: Int = 82, syncedAfter minutes: Double = 0, backup: BackupLabel = .backedUp) -> WidgetNews {
        let time = nine + minutes * 60
        return .pendant(PendantNews(battery: .init(percent: battery, isCharging: false), batteryAsOf: time, lastSync: time, backup: backup))
    }

    @Test func whatTheAppWritesIsWhatTheWidgetReads() throws {
        var writer = WidgetWriter(file: WidgetNewsFile(folder: folder))
        #expect(WidgetNewsFile(folder: folder).read() == nil)
        #expect(try writer.write(news()))
        #expect(WidgetNewsFile(folder: folder).read() == news())
    }

    @Test func behindTheLockTheFileHoldsNothingElse() throws {
        var writer = WidgetWriter(file: WidgetNewsFile(folder: folder))
        _ = try writer.write(news())
        #expect(try writer.write(.locked))
        let text = try String(contentsOf: folder.appending(path: "widget.json"), encoding: .utf8)
        #expect(text == #"{"locked":{}}"#)
    }

    @Test func newsThatCannotBeReplacedIsRemoved() throws {
        let file = WidgetNewsFile(folder: folder.appending(path: "gone"))
        #expect(throws: (any Error).self) { try file.write(.locked) }
        var writer = WidgetWriter(file: WidgetNewsFile(folder: folder))
        _ = try writer.write(news())
        // A folder in the way of the new file.
        let url = folder.appending(path: "widget.json")
        try FileManager.default.removeItem(at: url)
        try FileManager.default.createDirectory(at: url.appending(path: "in the way"), withIntermediateDirectories: true)
        #expect(throws: (any Error).self) { _ = try writer.write(.locked) }
        #expect(WidgetNewsFile(folder: folder).read() == nil)
        #expect(try writer.write(.locked))
    }

    /// iOS draws a widget only some dozens of times a day.
    @Test func itIsDrawnAgainForWhatCanBeSeen() throws {
        var writer = WidgetWriter(file: WidgetNewsFile(folder: folder))
        _ = try writer.write(news())
        #expect(try !writer.write(news(syncedAfter: 9)))
        #expect(try writer.write(news(syncedAfter: 10)))
        #expect(try writer.write(news(battery: 81, syncedAfter: 11)))
        #expect(try writer.write(news(battery: 81, syncedAfter: 11, backup: .waiting)))
        var nextLaunch = WidgetWriter(file: WidgetNewsFile(folder: folder))
        #expect(try !nextLaunch.write(news(battery: 81, syncedAfter: 11, backup: .waiting)))
    }

    /// Otherwise every start of the app in the background would empty the widget until the pendant is near.
    @Test func whatIsNotKnownYetStaysAsItWas() throws {
        var writer = WidgetWriter(file: WidgetNewsFile(folder: folder))
        _ = try writer.write(news())
        var pendant = PendantSnapshot()
        pendant.link = .searching
        let said = { (hasPendant: Bool, backup: BackupStatus?, hasServer: Bool) in
            writer.news(pendant: pendant, hasPendant: hasPendant, lastSync: hasPendant ? nine : nil, backup: backup, hasServer: hasServer)
        }
        #expect(said(true, nil, true) == news())
        #expect(said(true, .serverNotReachable(recordings: 3), true) == news(backup: .serverNotReachable))
        #expect(said(true, nil, false) == .pendant(PendantNews(battery: .init(percent: 82, isCharging: false), batteryAsOf: nine, lastSync: nine)))
        #expect(said(false, nil, false) == .pendant(PendantNews()))

        pendant.link = .connected
        (pendant.battery, pendant.batteryAsOf) = (PendantBattery(percent: 40, milliamps: 200), nine + 60)
        #expect(said(true, nil, false) == .pendant(PendantNews(battery: .init(percent: 40, isCharging: true), batteryAsOf: nine + 60, lastSync: nine)))
    }

    @Test func anOldBatteryLevelIsNotShown() {
        let pendant = PendantNews(battery: .init(percent: 82, isCharging: false), batteryAsOf: nine)
        #expect(pendant.battery(at: nine + 23 * 3600)?.percent == 82)
        #expect(pendant.battery(at: nine + 24 * 3600) == nil)
        #expect(pendant.changes(after: nine) == [nine + 24 * 3600])
    }

    @Test func theDayOfTheLastSyncStaysRight() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try #require(TimeZone(identifier: "America/Chicago"))
        let time = { (day: Int, hour: Int, minute: Int) in
            try #require(calendar.date(from: DateComponents(year: 2026, month: 3, day: day, hour: hour, minute: minute)))
        }
        let sync = try time(14, 21, 5), locale = Locale(identifier: "en_US")
        let said = { (now: Date) in sync.dayAndTime(seenAt: now, calendar: calendar, locale: locale).replacing("\u{202F}", with: " ") }
        #expect(try said(time(14, 23, 59)) == "Today at 9:05 PM")
        #expect(try said(time(15, 0, 0)) == "Yesterday at 9:05 PM")
        #expect(try said(time(16, 0, 0)) == "March 14")
        #expect(try PendantNews(lastSync: sync).changes(after: time(14, 22, 0), calendar: calendar) == [time(15, 0, 0), time(16, 0, 0)])
    }
}
