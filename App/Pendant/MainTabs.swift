import Observation
import ServerKit
import SwiftUI

/// Which of the menu's screens is open.
@MainActor @Observable
final class Navigation {
    enum Place { case recordings, settings, search }
    enum WantedRecording: Hashable {
        case latest
        case moment(MomentLink)
    }

    var place = Place.recordings
    var settingsPath: [SettingsPage] = []
    var recordingsPath = NavigationPath()
    /// From a link or a shortcut, until the saved recordings have been read and it can be found among them.
    var wantedRecording: WantedRecording?
    /// Words from a shortcut, until Search has taken them.
    var wantedSearch: String?

    /// The app's own Settings, not iPhone's.
    func openSettings() {
        // Whatever was open there would cover the card this leads to.
        settingsPath = []
        place = .settings
    }
}

/// The app's screens, in the system's own menu. iOS 26 draws it as floating glass.
struct MainTabs: View {
    @State private var navigation = Navigation()

    var body: some View {
        TabView(selection: $navigation.place) {
            Tab("Recordings", systemImage: "waveform", value: .recordings) { RecordingsView() }
            Tab("Settings", systemImage: "gearshape", value: .settings) { SettingsView() }
            Tab("Search", systemImage: "magnifyingglass", value: .search, role: .search) { SearchView() }
        }
        .opensSearchField()
        .opensWhatWasAsked()
        .environment(navigation)
        .announcesBackup()
        .explainsRecordingFirst()
    }
}

private extension View {
    /// iOS 27 puts the search field in the menu only if choosing Search also starts a search. Otherwise
    /// it goes to the navigation bar, which Search hides. iOS 26 needs no help, and with this it would
    /// start a search on every visit.
    @ViewBuilder func opensSearchField() -> some View {
        if #available(iOS 27, *) { tabViewSearchActivation(.searchTabSelection) } else { self }
    }
}
