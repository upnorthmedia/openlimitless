import Foundation

/// Which alerts are on, what the rules remember, and what iOS has been told to show and when.
public struct AlertPlan: Codable, Equatable, Sendable {
    /// What has to change about the notification iOS holds for one alert.
    public struct Change: Equatable, Sendable {
        /// Takes back the one it holds, shown already or not.
        public let removes: Bool
        public let schedules: AlertRules.Due?
        fileprivate let result: AlertRules.Due?
    }

    private var turnedOn: [AppAlert: Date] = [:]
    private var rules = AlertRules()
    /// Only what iOS has taken. One whose time has passed was shown.
    private var scheduled: [AppAlert: AlertRules.Due] = [:]

    public init() {}

    /// The latest of all that were heard of, in earlier launches too.
    public var lastSync: Date? { rules.lastSync }

    public func isOn(_ alert: AppAlert) -> Bool { turnedOn[alert] != nil }

    public mutating func turn(_ alert: AppAlert, on: Bool, at now: Date) {
        if !on { noteWhatWasTold(at: now) }
        turnedOn[alert] = on ? turnedOn[alert] ?? now : nil
    }

    public mutating func hear(_ news: AlertNews, at now: Date) {
        if news.isStorageNearlyFull == false { noteWhatWasTold(at: now) }
        rules.hear(news, at: now)
    }

    private mutating func noteWhatWasTold(at now: Date) {
        if let storage = scheduled[.storageNearlyFull], storage.at <= now { rules.nearlyFullTold = storage.at }
    }

    /// Nil when iOS holds the right one. Nothing counts as changed until `made` hears that it was.
    public func change(to alert: AppAlert, isLocked: Bool, at now: Date, waits: AlertRules.Waits = .init()) -> Change? {
        var due = turnedOn[alert].flatMap { rules.due(alert, on: $0, waits: waits) }
        if isLocked { due = due.map { .init(at: $0.at, words: .locked) } }
        let old = scheduled[alert]
        guard due != old else { return nil }
        // Once shown, only its words can still be wrong: they said something and the lock is on now.
        if let old, old.at <= now, old.at == due?.at { return Change(removes: isLocked, schedules: nil, result: due) }
        return Change(removes: old != nil, schedules: due, result: due)
    }

    /// - Parameter isTaken: whether iOS took what the change schedules. If not, it is due again with the next news.
    public mutating func made(_ change: Change, to alert: AppAlert, isTaken: Bool) {
        scheduled[alert] = isTaken ? change.result : nil
    }

    /// Goes by what iOS really holds after a launch. The app can have ended between telling iOS and noting it.
    public mutating func compare(with held: [AppAlert: AlertRules.Due], at now: Date) {
        for alert in AppAlert.allCases {
            if let due = held[alert] {
                scheduled[alert] = due
            } else if let due = scheduled[alert], due.at > now {
                scheduled[alert] = nil
            }
        }
    }
}
