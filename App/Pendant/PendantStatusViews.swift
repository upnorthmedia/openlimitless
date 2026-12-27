import PendantKit
import SwiftUI

extension PendantSnapshot.Link {
    var symbolName: String {
        switch self {
        case .connected: "checkmark.circle.fill"
        case .problem: "exclamationmark.triangle"
        default: "circle.dotted"
        }
    }

    var title: String {
        switch self {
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

    var detail: String? {
        switch self {
        case .stopped: "Connect to move recordings to this iPhone. Once saved here, they're cleared from the pendant."
        case .searching: "Keep it nearby. Close the Limitless app if it's open."
        case .connecting: "If iPhone asks to pair, tap Pair."
        case .connected: nil
        case .problem(.bluetoothOff): "Turn on Bluetooth to connect. If it's already on, restart your iPhone."
        case .problem(.bluetoothNotAllowed): "Allow Bluetooth for Wordfob in Settings."
        case .problem(.bluetoothUnsupported): "This device can't connect to a pendant."
        case .problem(.pairingRefused): "It may still be paired to another phone. It can only be paired to one at a time."
        case .problem(.pairingForgotten):
            "The pendant no longer recognizes this iPhone. In Settings > Bluetooth, forget Pendant, then connect again."
        }
    }
}

extension PendantStatus.Storage {
    var text: String { "Pendant storage \(usedFraction.formatted(.percent.precision(.fractionLength(0)))) full" }
    static let warning = "It stops recording when it's full."
}

/// The one button that moves things on, for what the pendant is doing now.
struct PendantAction: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        switch model.pendant.link {
        case .stopped, .problem(.pairingRefused), .problem(.pairingForgotten):
            Button("Connect pendant") { model.connect() }.filledButton().disabled(model.setup?.isRunning == true)
        case .problem(.bluetoothNotAllowed):
            Link("Open Settings", destination: URL(string: UIApplication.openSettingsURLString)!).fontWeight(.semibold)
        case .searching, .connecting:
            Button("Stop looking") { model.disconnect() }.buttonStyle(.bordered)
        case .connected:
            // Without the button's place, rows below it would move under a finger when a sync starts by itself.
            syncNow.disabled(isSyncing)
        case .problem:
            EmptyView()
        }
    }

    private var isSyncing: Bool { if case .running = model.pendant.sync { true } else { false } }

    @ViewBuilder private var syncNow: some View {
        let button = Button("Sync now") { model.syncNow() }
        // Waiting could cost audio.
        if model.pendant.storage?.isNearlyFull == true { button.filledButton() } else { button.buttonStyle(.bordered) }
    }
}

struct SyncProgress: View {
    let done: Int
    let total: Int

    var body: some View {
        ProgressView(value: total > 0 ? Double(done) / Double(total) : 0) {
            Text(total > 0 ? "Copying recordings" : "Checking for recordings").font(.subheadline)
        }
    }
}
