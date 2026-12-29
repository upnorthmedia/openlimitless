import ExtrasKit
import SwiftUI

/// What the app may do around its own screens, each with a switch.
struct ExtrasSection: View {
    @Environment(Extras.self) private var extras

    var body: some View {
        @Bindable var extras = extras
        PageGroup(
            name: "This iPhone",
            footer: extras.lock.isOn ? "While the lock is on, the widget shows nothing, and alerts and Siri give no details." : nil
        ) {
            LockSwitch()
            PageLink(page: SettingsPage.alerts) {
                HStack {
                    Text("Alerts")
                    Spacer()
                    Text(extras.canAlert ? "On" : "Off").font(.words).foregroundStyle(.secondary)
                }
            }
            Toggle("Siri and shortcuts", isOn: $extras.shortcutsAreOn).rowHeight()
            Toggle("Widget", isOn: $extras.widgetIsOn).rowHeight()
        }
    }
}

/// Changes only once the owner has shown who they are, so it can go back by itself.
private struct LockSwitch: View {
    @Environment(Extras.self) private var extras

    var body: some View {
        Toggle(isOn: Binding { extras.lock.isOn } set: { on in Task { await extras.turnLock(on: on) } }) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Lock with \(OwnerChecks.method.name)")
                if let problem { Text(problem).font(.small) }
            }
        }
        .disabled(extras.lock.isAsking)
        .rowHeight()
    }

    private var problem: String? {
        switch extras.lock.problem {
        case nil: nil
        case .notRecognized: "That didn't work. Try again."
        case .noPasscode: "Set a passcode in the iPhone's Settings first."
        case .cannotSave: "This iPhone couldn't save that. Check that it has free space."
        }
    }
}

/// A switch for each alert, and what to do when iOS doesn't let the app alert.
struct AlertsView: View {
    @Environment(Extras.self) private var extras

    var body: some View {
        PageList {
            if extras.alertsAreRefused {
                Section {
                    IconColumn {
                        VStack(alignment: .leading, spacing: 12) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Notifications are off").font(.rowTitle)
                                Text("Allow them for Wordfob in the iPhone's Settings to get alerts.").font(.detail)
                            }
                            Link("Open Settings", destination: URL(string: UIApplication.openNotificationSettingsURLString)!).outlinedButton()
                        }
                    } icon: {
                        Image(systemName: "bell.slash").foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                }
            }
            Section {
                AlertSwitch(.storageNearlyFull, "Pendant storage nearly full", "The pendant stops recording when it's full.")
                AlertSwitch(.noSync, "No sync for a day", "New recordings stay only on the pendant until it syncs.")
                if extras.hasServer {
                    AlertSwitch(.backupFailing, "Backup failing", "When nothing was backed up for a day, or your server refuses this iPhone.")
                }
            }
            .disabled(extras.alertsAreRefused)
        }
        .inkBar("Alerts")
    }
}

private struct AlertSwitch: View {
    let alert: AppAlert
    let title: String
    let detail: String

    @Environment(Extras.self) private var extras

    init(_ alert: AppAlert, _ title: String, _ detail: String) {
        self.alert = alert
        self.title = title
        self.detail = detail
    }

    var body: some View {
        Toggle(isOn: Binding { extras.isOn(alert) } set: { on in Task { await extras.turn(alert, on: on) } }) {
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                Text(detail).font(.small).foregroundStyle(.secondary)
            }
        }
    }
}
