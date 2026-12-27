import ExtrasKit
import Foundation
import os
import UserNotifications

/// Hands the alerts to iOS, which shows them at their time whether or not the app runs.
@MainActor final class Notifications: NSObject, UNUserNotificationCenterDelegate {
    /// Called when somebody taps one.
    var opened: @MainActor () -> Void = {}

    private nonisolated static let log = Logger(subsystem: "Pendant", category: "alerts")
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

    func perform(_ steps: [AlertPlan.Step]) {
        for step in steps {
            switch step {
            case .remove(let alert):
                center.removePendingNotificationRequests(withIdentifiers: [alert.rawValue])
                center.removeDeliveredNotifications(withIdentifiers: [alert.rawValue])
            case .schedule(let alert, let words, let time):
                let content = UNMutableNotificationContent()
                content.title = words.title ?? ""
                content.body = words.body
                content.sound = .default
                let wait = UNTimeIntervalNotificationTrigger(timeInterval: max(1, time.timeIntervalSinceNow), repeats: false)
                center.add(UNNotificationRequest(identifier: alert.rawValue, content: content, trigger: wait)) { error in
                    if let error { Self.log.error("Could not schedule an alert: \(error.localizedDescription, privacy: .public)") }
                }
            }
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
        MainActor.assumeIsolated { opened() }
        done()
    }
}
