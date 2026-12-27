import Foundation
import PendantKit
import ServerKit
import WidgetSupport

/// Decides what the widget may know, and when it is worth drawing again.
public struct WidgetWriter {
    /// iOS lets a widget be drawn only some dozens of times a day, and a pendant nearby reports every minute or so.
    static let restBetweenSyncTimes: TimeInterval = 10 * 60

    private let file: WidgetNewsFile
    private var written: WidgetNews?

    public init(file: WidgetNewsFile) {
        self.file = file
        written = file.read()
    }

    /// - Returns: Whether the widget has something new to show.
    public mutating func write(_ news: WidgetNews) throws -> Bool {
        guard Self.isWorthDrawing(news, after: written) else { return false }
        // If this fails there is no file, so the next news is written whatever it says.
        written = nil
        try file.write(news)
        written = news
        return true
    }

    static func isWorthDrawing(_ news: WidgetNews, after old: WidgetNews?) -> Bool {
        guard case .pendant(let new) = news, case .pendant(var old) = old else { return news != old }
        func isLater(_ time: Date?, than before: Date?) -> Bool {
            guard let time, let before else { return time != before }
            return abs(time.timeIntervalSince(before)) >= restBetweenSyncTimes
        }
        if isLater(new.lastSync, than: old.lastSync) || isLater(new.batteryAsOf, than: old.batteryAsOf) { return true }
        (old.lastSync, old.batteryAsOf) = (new.lastSync, new.batteryAsOf)
        return new != old
    }
}

extension PendantNews.Battery {
    public init(_ battery: PendantBattery) {
        self.init(percent: battery.percent, isCharging: battery.isCharging)
    }
}

extension BackupStatus {
    public var label: BackupLabel {
        switch self {
        case .backedUp: .backedUp
        case .backingUp: .backingUp
        case .waiting: .waiting
        case .serverNotReachable: .serverNotReachable
        }
    }
}
