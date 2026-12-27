import ExtrasKit
import Foundation
import Observation
import os
import PendantKit
import ServerKit
import WidgetKit
import WidgetSupport

/// What the app does around its own screens: the lock, alerts, shortcuts and the widget.
@MainActor @Observable
final class Extras {
    /// A place somebody asked for from outside the app. It waits for the unlock.
    enum Wanted: Equatable {
        case settings
        case search(String)
        case recording(Navigation.WantedRecording)

        /// Nil when the link is for something else, such as pairing.
        init?(_ link: URL) {
            if let moment = MomentLink(link) {
                self = .recording(.moment(moment))
            } else if link == PendantNews.link {
                self = .settings
            } else {
                return nil
            }
        }
    }

    let lock: AppLock
    /// Nil while the choices can't be read. Nothing is told to iOS or the widget then.
    private(set) var settings: ExtrasSettings?
    /// Whether iOS keeps the app from alerting, as of the last look.
    private(set) var alertsAreRefused = false
    var wanted: Wanted?

    private static let log = Logger(subsystem: "Pendant", category: "extras")

    @ObservationIgnored private let model: AppModel
    @ObservationIgnored private let server: ServerConnection
    @ObservationIgnored private let file = ExtrasSettingsFile(folder: AppModel.folder)
    @ObservationIgnored private let notifications = Notifications()
    @ObservationIgnored private let cover: LockCover
    @ObservationIgnored private var widget = WidgetNewsFile.shared.map(WidgetWriter.init)

    init(model: AppModel, server: ServerConnection) {
        self.model = model
        self.server = server
        lock = AppLock(setting: LockSetting(folder: AppModel.folder), check: OwnerChecks.make())
        cover = LockCover(lock: lock)
        notifications.opened = { [weak self] in self?.wanted = .settings }
        follow()
    }

    // MARK: - Choices

    func isOn(_ alert: AppAlert) -> Bool { settings?.alerts.isOn(alert) ?? false }

    var hasServer: Bool { server.state != .notPaired }

    /// Whether one is on that can come.
    var canAlert: Bool { !alertsAreRefused && AppAlert.allCases.contains { isOn($0) && ($0 != .backupFailing || hasServer) } }

    /// iOS asks the person the first time. Without a yes the alert stays off.
    func turn(_ alert: AppAlert, on: Bool) async {
        if on {
            await notifications.ask()
            await lookWhetherAlertsAreAllowed()
            guard !alertsAreRefused else { return }
        }
        change { $0.alerts.turn(alert, on: on, at: .now) }
    }

    func lookWhetherAlertsAreAllowed() async {
        alertsAreRefused = await notifications.areRefused()
    }

    var shortcutsAreOn: Bool {
        get { settings?.shortcutsAreOn ?? true }
        set { change { $0.shortcutsAreOn = newValue } }
    }

    var widgetIsOn: Bool {
        get { settings?.widgetIsOn ?? true }
        set { change { $0.widgetIsOn = newValue } }
    }

    private func change(_ change: (inout ExtrasSettings) -> Void) {
        guard var changed = settings else { return }
        change(&changed)
        guard changed != settings else { return }
        do { try file.write(changed) } catch {
            // The switch goes back to what the next launch will find.
            return Self.log.error("Could not save the settings: \(error.localizedDescription, privacy: .public)")
        }
        settings = changed
    }

    // MARK: - Following the app

    /// Runs on every change of what alerts and the widget are about. iOS can start the app with no screen, so
    /// this doesn't hang on a view.
    private func follow() {
        let facts = withObservationTracking {
            _ = settings
            return Facts(model: model, server: server, isLockOn: lock.isOn)
        } onChange: { [weak self] in
            Task { @MainActor in self?.follow() }
        }
        if settings == nil {
            do { settings = try file.read() } catch {
                Self.log.error("Could not read the settings: \(error.localizedDescription, privacy: .public)")
            }
            // Setting it comes back here. Without it, the next change does.
            return
        }
        tellNotifications(facts)
        tellWidget(facts)
    }

    private func tellNotifications(_ facts: Facts) {
        var steps: [AlertPlan.Step] = []
        let news = AlertNews(
            pendant: facts.pendant, lastSync: facts.lastSync, hasPendant: facts.hasPendant,
            backup: facts.backup, hasServer: facts.hasServer
        )
        change { steps = $0.alerts.follow(news, isLocked: facts.isLockOn, at: .now, waits: Self.waits) }
        notifications.perform(steps)
    }

    private func tellWidget(_ facts: Facts) {
        guard var widget, let settings else { return }
        let news: WidgetNews
        if facts.isLockOn {
            news = .locked
        } else if !settings.widgetIsOn {
            news = .off
        } else {
            guard facts.hasReadRecordings else { return }
            news = widget.news(
                pendant: facts.pendant, hasPendant: facts.hasPendant, lastSync: facts.lastSync,
                backup: facts.backup, hasServer: facts.hasServer, at: .now
            )
        }
        do {
            if try widget.write(news) { WidgetCenter.shared.reloadAllTimelines() }
        } catch {
            Self.log.error("Could not write the widget's news: \(error.localizedDescription, privacy: .public)")
            // The file is gone now, and the widget still shows what was in it.
            WidgetCenter.shared.reloadAllTimelines()
        }
        self.widget = widget
    }

    private struct Facts {
        let pendant: PendantSnapshot
        let hasPendant: Bool
        let lastSync: Date?
        let backup: BackupStatus?
        let hasServer: Bool
        let hasReadRecordings: Bool
        let isLockOn: Bool

        @MainActor init(model: AppModel, server: ServerConnection, isLockOn: Bool) {
            pendant = model.pendant
            // Only a real iPhone has a list of the pendants set up on it.
            hasPendant = model.setup?.hasPendant ?? true
            let finished = model.syncs.first { if case .finished = $0.ending { true } else { false } }
            lastSync = pendant.lastSyncedAt ?? finished?.endedAt
            hasReadRecordings = model.hasReadRecordings
            // Before the recordings are read, none of them would count as waiting.
            backup = hasReadRecordings ? model.backup?.status(of: model.recordings) : nil
            hasServer = server.state != .notPaired
            self.isLockOn = isLockOn
        }
    }

    /// `-ADayLasts 20` makes it 20 seconds, for a UI test.
    private static let waits: AlertRules.Waits = {
        #if targetEnvironment(simulator)
        let day = UserDefaults.standard.double(forKey: "ADayLasts")
        if day > 0 { return AlertRules.Waits(day: day, storage: day / 4) }
        #endif
        return AlertRules.Waits()
    }()
}
