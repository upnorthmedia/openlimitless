import PendantKit
import SwiftUI

/// The one thing about the pendant that needs you, with the button that fixes it. The rest of the
/// row opens Settings, which has the whole story.
struct AlertRow: View {
    let alert: PendantAlert

    @Environment(AppModel.self) private var model
    @Environment(Navigation.self) private var navigation

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(words.title).font(.headline)
                    if let detail = words.detail { Text(detail).font(.subheadline) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isButton)
                .accessibilityHint("Opens Settings")
                .accessibilityAction(.default, navigation.openSettings)
                if model.pendant.link == .connected, case .running(let done, let total) = model.pendant.sync {
                    SyncProgress(done: done, total: total)
                }
                // Only the pendant's own button turns recording on.
                if alert != .recordingOff { PendantAction() }
            }
        } icon: {
            Image(systemName: symbolName).foregroundStyle(costsAudio ? .red : .secondary)
        }
        .padding(.vertical, 4)
        .contentShape(.rect)
        .onTapGesture(perform: navigation.openSettings)
    }

    /// The card's own words, so both places say the same.
    private var words: (title: String, detail: String?) {
        switch alert {
        case .notConnected: (PendantSnapshot.Link.stopped.title, PendantSnapshot.Link.stopped.detail)
        case .link(let problem): (PendantSnapshot.Link.problem(problem).title, PendantSnapshot.Link.problem(problem).detail)
        case .recordingOff: ("Recording is off", "Hold the pendant's button to turn it on.")
        case .storageNearlyFull(let storage): (storage.text, PendantStatus.Storage.warning)
        case .audioHeldUp(let audio): (audio.title, audio.detail)
        case .audioMissing: ("Some audio didn't arrive", "Sync again to retry.")
        case .syncFailed(let message): (FailureWords(message).title, FailureWords(message).advice)
        }
    }

    private var symbolName: String { alert == .notConnected ? PendantSnapshot.Link.stopped.symbolName : "exclamationmark.triangle" }

    private var costsAudio: Bool { if case .storageNearlyFull = alert { true } else { false } }
}
