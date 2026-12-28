import PendantKit
import SwiftUI

/// The newest recording, asked for by a shortcut. Each time is a new page, so asking again plays again.
struct LatestRecording: Hashable {
    let recording: Recording
    private let id = UUID()

    init(_ recording: Recording) { self.recording = recording }
}

extension View {
    /// Goes to what a shortcut, a link or a notification asked for, once the app is unlocked.
    func opensWhatWasAsked() -> some View { modifier(OpeningWhatWasAsked()) }
}

private struct OpeningWhatWasAsked: ViewModifier {
    @Environment(Extras.self) private var extras
    @Environment(Navigation.self) private var navigation
    @Environment(AppModel.self) private var model
    @Environment(SampleMode.self) private var samples

    func body(content: Content) -> some View {
        content
            .onChange(of: extras.wanted, initial: true, open)
            // The screens behind the lock stay as they were left.
            .onChange(of: extras.lock.isLocked, open)
    }

    private func open() {
        // The samples' tabs, over the real ones, hear of it as well, and it is always about the real ones.
        guard !model.isSample, let wanted = extras.wanted, !extras.lock.isLocked else { return }
        extras.wanted = nil
        samples.leave {
            switch wanted {
            case .settings: navigation.openSettings()
            case .search(let words):
                navigation.wantedSearch = words
                navigation.place = .search
            case .recording(let recording):
                navigation.wantedRecording = recording
                navigation.place = .recordings
            }
        }
    }
}

extension AppModel {
    /// Nil also when all there is was encrypted for the Limitless app.
    var latestPlayable: Recording? { recordings.first { $0.duration > 0 } }
}
