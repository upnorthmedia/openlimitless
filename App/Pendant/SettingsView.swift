import SwiftUI

enum SettingsPage: Hashable { case syncHistory, server, wordList, alerts, words, recentlyDeleted }

/// The pendant and the server: how each is doing, and what to do about it. Then who gets the words.
struct SettingsView: View {
    @Environment(Navigation.self) private var navigation
    @Environment(AppModel.self) private var model
    @Environment(SampleMode.self) private var samples

    var body: some View {
        @Bindable var navigation = navigation
        NavigationStack(path: $navigation.settingsPath) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    PendantBand()
                    PageGroup(name: "Server") {
                        if model.isSample {
                            Text("Transcripts and search come from a server you run. The samples bring their own answers, so nothing leaves this iPhone.")
                                .rowHeight()
                        } else {
                            BackupRow()
                            ServerRow()
                            PageLink(page: SettingsPage.wordList) { Text("Word list") }
                        }
                    }
                    // Its choices are about the person's own recordings, and would outlive the samples.
                    if !model.isSample { ExtrasSection() }
                    PrivacySection()
                    if !model.isSample {
                        PageGroup(name: "Samples", footer: "Made-up conversations that show what the app does. Your own recordings stay as they are.") {
                            Button(action: samples.open) { Text("Try sample recordings").font(.rowTitle).underline().rowHeight() }
                                .buttonStyle(.plain)
                        }
                    }
                    Color.clear.frame(height: 40)
                }
            }
            .beginsWithABand()
            .mainScreen("Settings")
            .navigationDestination(for: SettingsPage.self) { page in
                switch page {
                case .syncHistory: SyncHistoryView()
                case .server: ServerView()
                case .wordList: WordListView()
                case .alerts: AlertsView()
                case .words: WordsView()
                case .recentlyDeleted: RecentlyDeletedView()
                }
            }
        }
    }
}
