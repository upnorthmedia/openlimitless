import PendantKit
import SwiftUI

/// Connection, battery, storage and sync state of the pendant.
struct PendantCard: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var textSize

    private var pendant: PendantSnapshot { model.pendant }

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 12) {
                titleLine
                if let detail = pendant.link.detail { Text(detail).font(.subheadline).foregroundStyle(.secondary) }
                if pendant.link == .connected {
                    if pendant.isListening == false {
                        Text("Recording is off. Hold the pendant's button to turn it on.").font(.subheadline)
                    }
                    syncState
                    if let storage = pendant.storage { StorageMeter(storage: storage) }
                }
                if showsInterruption {
                    StatusLine(
                        "Your iPhone keeps ending the connection to the pendant. To stop that, restart your iPhone.",
                        systemImage: "exclamationmark.triangle"
                    )
                }
                PendantAction()
                PendantSetupNotice()
            }
        } icon: {
            Image(systemName: pendant.link.symbolName).foregroundStyle(pendant.link == .connected ? .green : .secondary)
        }
        .padding(.vertical, 4)
    }

    /// A problem with the link has its own sentence about what to do.
    private var showsInterruption: Bool {
        if case .problem = pendant.link { false } else { pendant.isInterrupted }
    }

    private var titleLine: some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
        return layout {
            Text(pendant.link.title).font(.headline)
            if !textSize.isAccessibilitySize { Spacer() }
            if let battery = pendant.battery, pendant.link == .connected {
                let isLow = battery.percent <= 15 && !battery.isCharging
                HStack(spacing: 4) {
                    Image(systemName: battery.symbolName).foregroundStyle(isLow ? .red : .secondary)
                    Text("\(battery.percent)%").monospacedDigit().foregroundStyle(isLow ? .primary : .secondary)
                }
                .font(.subheadline)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Battery \(battery.percent) percent\(battery.isCharging ? ", charging" : "")")
            }
        }
    }

    @ViewBuilder private var syncState: some View {
        switch pendant.sync {
        case .idle: EmptyView()
        case .running(let done, let total): SyncProgress(done: done, total: total)
        case .finished(let summary):
            if let audio = pendant.heldUp {
                VStack(alignment: .leading, spacing: 4) {
                    StatusLine(audio.title, systemImage: "exclamationmark.triangle")
                    Text(audio.detail).font(.footnote)
                }
            } else if summary.missingPages > 0 {
                StatusLine("Some audio didn't arrive. Sync again to retry.", systemImage: "exclamationmark.triangle")
            } else {
                Text("Up to date").font(.subheadline).foregroundStyle(.secondary)
            }
        case .failed(let message): StatusLine(FailureWords(message).sentence, systemImage: "exclamationmark.triangle")
        }
    }
}

private struct StorageMeter: View {
    let storage: PendantStatus.Storage

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(storage.text)
                .font(storage.isNearlyFull ? .subheadline : .footnote)
                .foregroundStyle(storage.isNearlyFull ? .primary : .secondary)
            if storage.isNearlyFull {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(.red).accessibilityHidden(true)
                    Text(PendantStatus.Storage.warning)
                }
                .font(.subheadline)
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
