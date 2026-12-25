import PendantKit
import SwiftUI

/// Connection, battery, storage and sync state of the pendant.
struct PendantCard: View {
    @Environment(AppModel.self) private var model

    private var pendant: PendantSnapshot { model.pendant }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Image(systemName: icon)
                    .foregroundStyle(pendant.link == .connected ? .green : .secondary)
                    .accessibilityHidden(true)
                Text(title).font(.headline)
                Spacer()
                if let battery = pendant.battery, pendant.link == .connected {
                    Label("\(battery.percent)%", systemImage: battery.symbolName)
                        .font(.subheadline)
                        .foregroundStyle(battery.percent <= 15 && !battery.isCharging ? .red : .secondary)
                        .accessibilityLabel("Battery \(battery.percent) percent\(battery.isCharging ? ", charging" : "")")
                }
            }
            if let detail { Text(detail).font(.subheadline).foregroundStyle(.secondary) }
            if pendant.link == .connected {
                syncState
                if let storage = pendant.storage { StorageMeter(storage: storage) }
            }
            actions
        }
        .padding(.vertical, 4)
    }

    private var icon: String {
        switch pendant.link {
        case .connected: "checkmark.circle.fill"
        case .problem: "exclamationmark.triangle"
        default: "circle.dotted"
        }
    }

    private var title: String {
        switch pendant.link {
        case .stopped: "Not connected"
        case .searching: "Looking for your pendant"
        case .connecting: "Connecting"
        case .connected: "Connected"
        case .problem(.bluetoothOff): "Bluetooth is off"
        case .problem(.bluetoothNotAllowed): "Bluetooth access is off"
        case .problem(.bluetoothUnsupported): "Bluetooth isn't available"
        case .problem(.pairingRefused): "Your pendant didn't pair"
        case .problem(.pairingForgotten): "Pairing needs a reset"
        }
    }

    private var detail: String? {
        switch pendant.link {
        case .stopped: "Connect to move recordings to this iPhone. Once saved here, they're cleared from the pendant."
        case .searching: "Keep it nearby. Close the Limitless app if it's open."
        case .connecting: "If iPhone asks to pair, tap Pair."
        case .connected:
            pendant.isListening == false ? "Recording is off. Hold the pendant's button to turn it on." : nil
        case .problem(.bluetoothOff): "Turn on Bluetooth to connect."
        case .problem(.bluetoothNotAllowed): "Allow Bluetooth for Pendant in Settings."
        case .problem(.bluetoothUnsupported): "This device can't connect to a pendant."
        case .problem(.pairingRefused): "It may still be paired to another phone. It can only be paired to one at a time."
        case .problem(.pairingForgotten):
            "The pendant no longer recognizes this iPhone. In Settings > Bluetooth, forget Pendant, then connect again."
        }
    }

    @ViewBuilder private var syncState: some View {
        switch pendant.sync {
        case .idle:
            EmptyView()
        case .running(let done, let total):
            ProgressView(value: total > 0 ? Double(done) / Double(total) : 0) {
                Text(total > 0 ? "Copying recordings" : "Checking for recordings").font(.subheadline)
            }
        case .finished(let summary) where summary.missingPages > 0:
            Label("Some audio didn't arrive. Sync again to retry.", systemImage: "exclamationmark.triangle")
                .font(.subheadline)
        case .finished:
            Label("Up to date", systemImage: "checkmark").font(.subheadline).foregroundStyle(.secondary)
        case .failed(let message):
            Label(message, systemImage: "exclamationmark.triangle").font(.subheadline)
        }
    }

    @ViewBuilder private var actions: some View {
        switch pendant.link {
        case .stopped, .problem(.pairingRefused), .problem(.pairingForgotten):
            Button("Connect pendant") { model.connect() }.filledButton()
        case .problem(.bluetoothNotAllowed):
            Link("Open Settings", destination: URL(string: UIApplication.openSettingsURLString)!).fontWeight(.semibold)
        case .searching, .connecting:
            Button("Stop looking") { model.disconnect() }.buttonStyle(.bordered)
        case .connected:
            if case .running = pendant.sync {
                EmptyView()
            } else {
                Button("Sync now") { model.syncIfConnected() }.buttonStyle(.bordered)
            }
        case .problem:
            EmptyView()
        }
    }
}

private struct StorageMeter: View {
    let storage: PendantStatus.Storage

    private var isNearlyFull: Bool { storage.usedFraction > 0.8 }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Pendant storage \(storage.usedFraction.formatted(.percent.precision(.fractionLength(0)))) full")
                .font(.footnote)
                .foregroundStyle(.secondary)
            if isNearlyFull {
                Text("It stops recording when it's full.").font(.footnote).foregroundStyle(.red)
            }
        }
    }
}

private extension PendantBattery {
    var symbolName: String {
        if isCharging { return "battery.100percent.bolt" }
        let nearestQuarter = Int((Double(percent) / 25).rounded()) * 25
        return "battery.\(min(max(nearestQuarter, 0), 100))percent"
    }
}
