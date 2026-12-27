import Foundation

/// All the widget knows. The app writes it, because the widget can reach neither the pendant nor the server.
///
/// With the lock on, and with the widget switched off, there is nothing else in the file, so no
/// mistake in the widget can show more.
public enum WidgetNews: Codable, Equatable, Sendable {
    case locked
    case off
    case pendant(PendantNews)
}

public struct PendantNews: Codable, Equatable, Sendable {
    public struct Battery: Codable, Equatable, Sendable {
        public let percent: Int
        public let isCharging: Bool

        public init(percent: Int, isCharging: Bool) {
            self.percent = percent
            self.isCharging = isCharging
        }

        public var symbolName: String {
            if isCharging { return "battery.100percent.bolt" }
            let nearestQuarter = Int((Double(percent) / 25).rounded()) * 25
            return "battery.\(min(max(nearestQuarter, 0), 100))percent"
        }

        public var isLow: Bool { percent <= 15 && !isCharging }

        public var spoken: String { "Battery \(percent) percent\(isCharging ? ", charging" : "")" }
    }

    /// Opens the app's Settings, which say more about all of this.
    public static let link = URL(string: "wordfob://settings")!

    public var battery: Battery?
    /// When the pendant last said so.
    public var batteryAsOf: Date?
    public var lastSync: Date?
    /// Nil without a server.
    public var backup: BackupLabel?

    public init(battery: Battery? = nil, batteryAsOf: Date? = nil, lastSync: Date? = nil, backup: BackupLabel? = nil) {
        self.battery = battery
        self.batteryAsOf = batteryAsOf
        self.lastSync = lastSync
        self.backup = backup
    }

    /// A pendant lasts a few days, so a level from the day before says nothing about it now.
    public static let batteryLasts: TimeInterval = 24 * 3600

    public func battery(at now: Date) -> Battery? {
        guard let batteryAsOf, now < batteryAsOf + Self.batteryLasts else { return nil }
        return battery
    }

    /// When the widget has to be drawn again although nothing new was written: "Today" turns into
    /// "Yesterday" at midnight, and the battery gets too old.
    public func changes(after now: Date, calendar: Calendar = .current) -> [Date] {
        var times: [Date] = []
        if lastSync != nil {
            var day = now
            for _ in 0..<2 {
                guard let next = calendar.nextDate(after: day, matching: DateComponents(hour: 0), matchingPolicy: .nextTime) else { break }
                times.append(next)
                day = next
            }
        }
        if battery != nil, let end = batteryAsOf.map({ $0 + Self.batteryLasts }), end > now { times.append(end) }
        return times.sorted()
    }
}

/// The words and icons DESIGN.md fixes for the backup, letter for letter.
public enum BackupLabel: String, Codable, CaseIterable, Sendable {
    case backedUp, backingUp, waiting, serverNotReachable

    public var text: String {
        switch self {
        case .backedUp: "Backed up"
        case .backingUp: "Backing up"
        case .waiting: "Waiting to back up"
        case .serverNotReachable: "Server not reachable"
        }
    }

    public var symbolName: String {
        switch self {
        case .backedUp: "checkmark"
        case .backingUp: "arrow.up"
        case .waiting: "clock"
        case .serverNotReachable: "exclamationmark.triangle"
        }
    }
}

extension Date {
    /// "Today at 9:05 AM". A widget is drawn hours before it is seen, so `DateFormatter` would
    /// call the wrong day today.
    public func dayAndTime(seenAt now: Date, calendar: Calendar = .current, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(date: .omitted, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone)
        let time = formatted(style)
        if calendar.isDate(self, inSameDayAs: now) { return "Today at \(time)" }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(self, inSameDayAs: yesterday) {
            return "Yesterday at \(time)"
        }
        style = Date.FormatStyle(locale: locale, calendar: calendar, timeZone: calendar.timeZone).month(.wide).day()
        return formatted(style)
    }
}
