import SwiftUI

enum SettingsPage: Hashable { case syncHistory, server, wordList, words }

/// The pendant and the server: how each is doing, and what to do about it. Then who gets the words.
struct SettingsView: View {
    @Environment(Navigation.self) private var navigation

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
                    ServerRow()
                    TryBackupAgain()
                    NavigationLink(value: SettingsPage.wordList) {
                        IconColumn { Text("Word list") } icon: { Image(systemName: "character.book.closed") }
                    }
                } header: {
                    SectionTitle("Server")
                }
                PrivacySection()
            }
            .mainScreen("Settings")
            .navigationDestination(for: SettingsPage.self) { page in
                switch page {
                case .syncHistory: SyncHistoryView()
                case .server: ServerView()
                case .wordList: WordListView()
                case .words: WordsView()
                }
            }
        }
    }
}
