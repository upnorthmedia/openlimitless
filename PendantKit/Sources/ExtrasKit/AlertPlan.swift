import Foundation

/// Which alerts are on, what the rules remember, and what iOS has been told to show and when.
public struct AlertPlan: Codable, Equatable, Sendable {
    public enum Step: Equatable, Sendable {
        /// Takes back the notification, shown already or not.
        case remove(AppAlert)
        case schedule(AppAlert, AlertWords, at: Date)
    }

    private var turnedOn: [AppAlert: Date] = [:]
    private var rules = AlertRules()
    private var scheduled: [AppAlert: AlertRules.Due] = [:]

    public init() {}

    public func isOn(_ alert: AppAlert) -> Bool { turnedOn[alert] != nil }

    public mutating func turn(_ alert: AppAlert, on: Bool, at now: Date) {
        turnedOn[alert] = on ? turnedOn[alert] ?? now : nil
    }

    /// Hears the news, and says what has to change about the notifications iOS holds.
    public mutating func follow(_ news: AlertNews, isLocked: Bool, at now: Date, waits: AlertRules.Waits = .init()) -> [Step] {
        rules.hear(news, at: now, waits: waits)
        var steps: [Step] = []
        for alert in AppAlert.allCases {
            var due = turnedOn[alert].flatMap { rules.due(alert, on: $0, waits: waits) }
            if isLocked { due = due.map { .init(at: $0.at, words: .locked) } }
            let old = scheduled[alert]
            guard due != old else { continue }
            scheduled[alert] = due
            // Once shown, only its words can still be wrong: they said something and the lock is on now.
            let isShown = old.map { $0.at <= now && $0.at == due?.at } ?? false
            if isShown, !isLocked { continue }
            if old != nil { steps.append(.remove(alert)) }
            if let due, !isShown { steps.append(.schedule(alert, due.words, at: due.at)) }
        }
        return steps
    }
}
