import ExtrasKit
import PendantKit
import SwiftUI
import WidgetSupport

/// Connection, battery, storage and sync state of the pendant, in the band at the top of Settings.
struct PendantBand: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var textSize

    private var pendant: PendantSnapshot { model.pendant }
    private var isConnected: Bool { pendant.link == .connected }

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Ledger(alignment: .top) {
                state
            } lead: {
                PendantMark()
                    .frame(width: 64)
                    .padding(.top, 2)
                    // A drawing says nothing, but this one tells whose state stands beside it.
                    .accessibilityElement()
                    .accessibilityLabel("Pendant")
                    .accessibilityAddTraits([.isHeader, .isStaticText])
            }
            if isConnected, let storage = pendant.storage { part("Storage") { StorageMeter(storage: storage) } }
            part("Sync") {
                VStack(alignment: .leading, spacing: 12) {
                    if isConnected { syncState }
                    Flow(spacing: 18, lineSpacing: 8) {
                        if isConnected { PendantAction() }
                        NavigationLink(value: SettingsPage.syncHistory) {
                            HStack(spacing: 4) {
                                Text("Sync history").font(.detailStrong)
                                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).accessibilityHidden(true)
                            }
                            .frame(minHeight: 44)
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
        .band(top: 10, bottom: 14)
    }

    private func part(_ name: String, @ViewBuilder content: () -> some View) -> some View {
        Ledger { content() } lead: { Text(name).font(.smallStrong).accessibilityAddTraits(.isHeader) }
    }

    private var state: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(pendant.link.title).font(.pageName).fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isHeader)
                    if isConnected || isInTheWay {
                        Image(systemName: pendant.link.symbolName)
                            .font(.title3)
                            .foregroundStyle(isConnected ? AnyShapeStyle(.green) : AnyShapeStyle(.primary))
                            .accessibilityHidden(true)
                    }
                }
                if let battery = pendant.battery.map(PendantNews.Battery.init), isConnected {
                    HStack(spacing: 5) {
                        Image(systemName: battery.symbolName).foregroundStyle(battery.isLow ? AnyShapeStyle(.red) : AnyShapeStyle(.secondary))
                        Text("Battery \(battery.percent)%").font(.detail).monospacedDigit().foregroundStyle(battery.isLow ? .primary : .secondary)
                    }
                    .font(.detail)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(battery.spoken)
                }
                if let detail = pendant.link.detail {
                    Text(detail).font(.detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            if isConnected, pendant.isListening == false {
                StatusLine("Recording is off. Hold the pendant's button to turn it on.", systemImage: "exclamationmark.triangle")
            }
            // A problem with the link has its own sentence about what to do.
            if pendant.isInterrupted, !isInTheWay {
                StatusLine(
                    "Your iPhone keeps ending the connection to the pendant. To stop that, restart your iPhone.",
                    systemImage: "exclamationmark.triangle"
                )
            }
            if !isConnected { PendantAction() }
            PendantSetupNotice()
        }
    }

    private var isInTheWay: Bool { if case .problem = pendant.link { true } else { false } }

    @ViewBuilder private var syncState: some View {
        switch pendant.sync {
        case .idle: EmptyView()
        case .running(let done, let total): SyncProgress(done: done, total: total)
        case .finished(let summary):
            if let audio = pendant.heldUp {
                VStack(alignment: .leading, spacing: 4) {
                    StatusLine(audio.title, systemImage: "exclamationmark.triangle")
                    Text(audio.detail).font(.small).fixedSize(horizontal: false, vertical: true)
                }
            } else if summary.missingPages > 0 {
                StatusLine("Some audio didn't arrive. Sync again to retry.", systemImage: "exclamationmark.triangle")
            } else {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Up to date").font(.detail)
                    if let time = model.syncs.first(where: \.hasFinished)?.endedAt { DayAndTime(time) }
                }
            }
        case .failed(let message): StatusLine(FailureWords(message).sentence, systemImage: "exclamationmark.triangle")
        }
    }
}

private extension SyncRecord {
    var hasFinished: Bool { if case .finished = ending { true } else { false } }
}

/// "Today at 9:05 AM", under what was true then.
struct DayAndTime: View {
    let time: Date

    init(_ time: Date) { self.time = time }

    private static let words: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .long
        formatter.timeStyle = .short
        formatter.doesRelativeDateFormatting = true
        return formatter
    }()

    var body: some View {
        // Turns "Today" into "Yesterday" while the app stays open.
        TimelineView(.everyMinute) { _ in
            Text(Self.words.string(from: time).inOneFont).font(.small).monospacedDigit().foregroundStyle(.secondary)
        }
    }
}

private struct StorageMeter: View {
    let storage: PendantStatus.Storage

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(storage.text).font(.detail)
            GeometryReader { space in
                ZStack(alignment: .leading) {
                    BandTrack()
                    Color(.words).frame(width: space.size.width * storage.usedFraction)
                }
            }
            .frame(height: 8)
            .clipShape(.capsule)
            .accessibilityHidden(true)
            if storage.isNearlyFull {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(.red).accessibilityHidden(true)
                    Text(PendantStatus.Storage.warning)
                }
                .font(.detail)
            }
        }
    }
}
