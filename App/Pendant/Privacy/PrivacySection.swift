import ServerKit
import SwiftUI

/// Who gets the words now, what was deleted, and the pages that say the rest.
struct PrivacySection: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        Section {
            if case .paired(let pairing) = server.state {
                NavigationLink(value: SettingsPage.words) {
                    IconColumn {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Who gets your words")
                            // A line each: "api.openai.com and Claude on my laptop" reads as if both were on the laptop.
                            ForEach(pairing.whoGetsWords, id: \.self) {
                                HostName($0).font(.subheadline).foregroundStyle(.secondary)
                            }
                        }
                    } icon: {
                        Image(systemName: "text.quote")
                    }
                }
                .accessibilityIdentifier("Who gets your words")
                // The server's settings may name another company since the app last asked.
                .task { await server.check() }
            }
            NavigationLink(value: SettingsPage.recentlyDeleted) {
                IconColumn { Text("Recently deleted") } icon: { Image(systemName: "trash") }
            }
            PageLink("Privacy policy", systemImage: "hand.raised", destination: PrivacyPages.policy)
            PageLink("Recording other people", systemImage: "person.2", destination: PrivacyPages.recordingOthers)
        } header: {
            SectionTitle("Privacy")
        }
    }
}

/// An icon for `IconColumn`. The one with two people is wider than its column.
struct PrivacyIcon: View {
    let systemName: String

    var body: some View {
        Image(systemName: systemName).imageScale(systemName == "person.2" ? .small : .medium)
    }
}

/// Opens a web page in the browser.
private struct PageLink: View {
    let title: String
    let systemImage: String
    let destination: URL

    init(_ title: String, systemImage: String, destination: URL) {
        self.title = title
        self.systemImage = systemImage
        self.destination = destination
    }

    var body: some View {
        Link(destination: destination) {
            HStack {
                IconColumn { Text(title) } icon: { PrivacyIcon(systemName: systemImage) }
                Spacer()
                Image(systemName: "arrow.up.right").imageScale(.small).foregroundStyle(.secondary).accessibilityHidden(true)
            }
            .foregroundStyle(Color(.label))
        }
        .accessibilityHint("Opens your browser")
    }
}

private extension ServerConnection.Pairing {
    /// "api.openai.com" and "2 tools". Empty until the server has said.
    var whoGetsWords: [String] {
        guard let languageModel, let tools else { return [] }
        var names: [String] = []
        if let host = languageModel.host { names.append(host) }
        if tools.count == 1 { names.append(tools[0].name) }
        if tools.count > 1 { names.append("\(tools.count) tools") }
        return names.isEmpty ? ["Only your server"] : names
    }
}
