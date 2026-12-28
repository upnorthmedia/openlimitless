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
            List {
                Section {
                    PendantCard()
                    NavigationLink(value: SettingsPage.syncHistory) {
                        IconColumn { Text("Sync history") } icon: { Image(systemName: "clock.arrow.circlepath") }
                    }
                } header: {
                    SectionTitle("Pendant")
                }
                Section {
                    if model.isSample {
                        Text("Transcripts and search come from a server you run. The samples bring their own answers, so nothing leaves this iPhone.")
                    } else {
                        ServerRow()
                        TryBackupAgain()
                        NavigationLink(value: SettingsPage.wordList) {
                            IconColumn { Text("Word list") } icon: { Image(systemName: "character.book.closed") }
                        }
                    }
                } header: {
                    SectionTitle("Server")
                }
                // Its choices are about the person's own recordings, and would outlive the samples.
                if !model.isSample { ExtrasSection() }
                PrivacySection()
                if !model.isSample {
                    Section {
                        Button("Try sample recordings", action: samples.open).fontWeight(.semibold)
                    } footer: {
                        Text("Made-up conversations that show what the app does. Your own recordings stay as they are.")
                    }
                }
            }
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
