import ExtrasKit
import Foundation
import Observation
import os
import PendantKit
import ServerKit
import UIKit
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
    /// Nil while the choices can't be read. Until then nothing is on but the lock.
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
    @ObservationIgnored private var hasComparedAlerts = false
    @ObservationIgnored private var isTellingAlerts = false
    @ObservationIgnored private var hasMoreToTell = false

    init(model: AppModel, server: ServerConnection) {
        self.model = model
        self.server = server
        lock = AppLock(setting: LockSetting(folder: AppModel.folder), check: OwnerChecks.make())
        cover = LockCover(lock: lock)
        notifications.opened = { [weak self] in self?.wanted = .settings }
        model.setup?.mayShowSheet = { [lock] in !lock.isCovering }
        // The passcode was typed for the first time since the iPhone started.
        NotificationCenter.default.addObserver(
            forName: UIApplication.protectedDataDidBecomeAvailableNotification, object: nil, queue: nil
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.readSettings() }
        }
        follow()
    }

    // MARK: - Choices

    /// Turned on, it takes back right away what the app has told outside itself.
    func turnLock(on: Bool) async {
        let wasOn = lock.isOn
        await lock.turn(on: on)
        // One that stays on, because somebody else tried to turn it off, has no details out there.
        guard lock.isOn, !wasOn else { return }
        notifications.remove(AppAlert.allCases)
        tellWidget(.locked)
    }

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
        choose { $0.alerts.turn(alert, on: on, at: .now) }
    }

    /// The person can go to iOS's Settings and back, so this is asked each time the app comes to the front.
    func lookWhetherAlertsAreAllowed() async {
        let areRefused = await notifications.areRefused()
        if areRefused != alertsAreRefused { alertsAreRefused = areRefused }
    }

    var shortcutsAreOn: Bool {
        get { settings?.shortcutsAreOn ?? false }
        set { choose { $0.shortcutsAreOn = newValue } }
    }

    var widgetIsOn: Bool {
        get { settings?.widgetIsOn ?? false }
        set { choose { $0.widgetIsOn = newValue } }
    }

    func readSettings() {
        guard settings == nil else { return }
        do { settings = try file.read() } catch {
            Self.log.error("Could not read the settings: \(error.localizedDescription, privacy: .public)")
        }
    }

    /// A switch that can't be saved goes back to what the next launch will find.
    private func choose(_ change: (inout ExtrasSettings) -> Void) {
        guard var changed = settings else { return }
        change(&changed)
        if changed != settings, save(changed) { settings = changed }
    }

    /// Counts whether or not it can be saved. Forgotten, the same alert would come again and again.
    private func remember(_ change: (inout AlertPlan) -> Void) {
        guard var changed = settings else { return }
        change(&changed.alerts)
        guard changed != settings else { return }
        settings = changed
        _ = save(changed)
    }

    private func save(_ settings: ExtrasSettings) -> Bool {
        do {
            try file.write(settings)
            return true
        } catch {
            Self.log.error("Could not save the settings: \(error.localizedDescription, privacy: .public)")
            return false
        }
    }

    // MARK: - Following the app

    /// Runs on every change of what alerts and the widget are about. iOS can start the app with no screen, so
    /// this doesn't hang on a view.
    private func follow() {
        let facts = withObservationTracking {
            _ = (settings, alertsAreRefused)
            return Facts(model: model, server: server, isLockOn: lock.isOn)
        } onChange: { [weak self] in
            Task { @MainActor in self?.follow() }
        }
        readSettings()
        remember {
            let news = AlertNews(
                pendant: facts.pendant, lastSync: facts.lastSync, hasPendant: facts.hasPendant,
                backup: facts.backup, lastBackup: facts.lastBackup, server: facts.server
            )
            $0.hear(news, at: .now)
        }
        tellAlerts()
        tellWidget(facts)
    }

    /// One at a time: iOS takes a moment to answer, and what there is to tell can change meanwhile.
    private func tellAlerts() {
        hasMoreToTell = true
        guard !isTellingAlerts else { return }
        isTellingAlerts = true
        Task {
            while hasMoreToTell {
                hasMoreToTell = false
                await compareAlerts()
                for alert in AppAlert.allCases { await tell(alert) }
            }
            isTellingAlerts = false
        }
    }

    /// Once in every launch, before anything new is told.
    private func compareAlerts() async {
        guard !hasComparedAlerts else { return }
        var held = await notifications.held()
        if lock.isOn {
            // This doesn't wait for choices that can't be read yet.
            notifications.remove(held.filter { $0.value.words != .locked }.map(\.key))
            held = held.filter { $0.value.words == .locked }
        }
        guard settings != nil else { return }
        hasComparedAlerts = true
        remember { $0.compare(with: held, at: .now) }
    }

    private func tell(_ alert: AppAlert) async {
        guard let change = settings?.alerts.change(to: alert, isLocked: lock.isOn, at: .now, waits: Self.waits) else { return }
        if change.removes { notifications.remove([alert]) }
        var isTaken = true
        if let due = change.schedules {
            isTaken = if alertsAreRefused { false } else { await notifications.schedule(alert, due) }
            // Once it is allowed again, that starts another round.
            if !isTaken { await lookWhetherAlertsAreAllowed() }
        }
        remember { $0.made(change, to: alert, isTaken: isTaken) }
    }

    private func tellWidget(_ facts: Facts) {
        // Whatever the choices are, and also while they can't be read.
        if facts.isLockOn { return tellWidget(.locked) }
        guard let settings else { return }
        guard settings.widgetIsOn else { return tellWidget(.off) }
        guard facts.hasReadRecordings, let widget else { return }
        tellWidget(widget.news(
            pendant: facts.pendant, hasPendant: facts.hasPendant, lastSync: settings.alerts.lastSync,
            backup: facts.backup, hasServer: hasServer
        ))
    }

    private func tellWidget(_ news: WidgetNews) {
        guard var widget else { return }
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
        let lastBackup: Date?
        let server: ServerConnection.State
        let hasReadRecordings: Bool
        let isLockOn: Bool

        @MainActor init(model: AppModel, server: ServerConnection, isLockOn: Bool) {
            pendant = model.pendant
            // Only a real iPhone has a list of the pendants set up on it.
            hasPendant = model.setup?.hasPendant ?? true
            let finished = model.syncs.first { if case .finished = $0.ending { true } else { false } }
            lastSync = [pendant.lastSyncedAt, finished?.endedAt].compactMap(\.self).max()
            hasReadRecordings = model.hasReadRecordings
            // Before the recordings are read, none of them would count as waiting.
            backup = hasReadRecordings ? model.backup?.status(of: model.recordings) : nil
            lastBackup = model.backup?.confirmedAt
            self.server = server.state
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
