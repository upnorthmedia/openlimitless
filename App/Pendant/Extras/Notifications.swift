import ExtrasKit
import Foundation
import os
import UserNotifications

/// Hands the alerts to iOS, which shows them at their time whether or not the app runs.
@MainActor final class Notifications: NSObject, UNUserNotificationCenterDelegate {
    /// Called when somebody taps one.
    var opened: @MainActor () -> Void = {}

    private static let log = Logger(subsystem: "Pendant", category: "alerts")
    /// The time an alert is due goes along with it. Asked later, iOS counts its wait from then.
    private static let dueKey = "due"
    private let center = UNUserNotificationCenter.current()

    override init() {
        super.init()
        // A tap that starts the app is told only to a delegate that is there before the start is over.
        center.delegate = self
    }

    func ask() async {
        do { _ = try await center.requestAuthorization(options: [.alert, .sound]) } catch {
            Self.log.error("Could not ask for notifications: \(error.localizedDescription, privacy: .public)")
        }
    }

    func areRefused() async -> Bool {
        await center.notificationSettings().authorizationStatus == .denied
    }

    /// The alerts iOS has, shown or still to come.
    func held() async -> [AppAlert: AlertRules.Due] {
        let requests = await center.deliveredNotifications().map(\.request) + center.pendingNotificationRequests()
        var held: [AppAlert: AlertRules.Due] = [:]
        for request in requests {
            guard let alert = AppAlert(rawValue: request.identifier) else { continue }
            let due = request.content.userInfo[Self.dueKey] as? Double ?? 0
            let title = request.content.title
            let words = AlertWords(title: title.isEmpty ? nil : title, body: request.content.body)
            held[alert] = AlertRules.Due(at: Date(timeIntervalSinceReferenceDate: due), words: words)
        }
        return held
    }

    /// Shown already or not.
    func remove(_ alerts: [AppAlert]) {
        center.removePendingNotificationRequests(withIdentifiers: alerts.map(\.rawValue))
        center.removeDeliveredNotifications(withIdentifiers: alerts.map(\.rawValue))
    }

    /// - Returns: Whether iOS took it.
    func schedule(_ alert: AppAlert, _ due: AlertRules.Due) async -> Bool {
        let content = UNMutableNotificationContent()
        content.title = due.words.title ?? ""
        content.body = due.words.body
        content.sound = .default
        content.userInfo = [Self.dueKey: due.at.timeIntervalSinceReferenceDate]
        let wait = UNTimeIntervalNotificationTrigger(timeInterval: max(1, due.at.timeIntervalSinceNow), repeats: false)
        do {
            try await center.add(UNNotificationRequest(identifier: alert.rawValue, content: content, trigger: wait))
            return true
        } catch {
            Self.log.error("Could not schedule an alert: \(error.localizedDescription, privacy: .public)")
            return false
        }
    }

    // Not the async ones: Swift ends those off the main thread, where UIKit stops the app.

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
        withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        done([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void
    ) {
        Task { @MainActor in opened() }
        done()
    }
}
