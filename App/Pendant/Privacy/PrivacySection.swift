import ServerKit
import SwiftUI

/// Who gets the words now, what was deleted, and the pages that say the rest.
struct PrivacySection: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        PageGroup(name: "Privacy") {
            if case .paired(let pairing) = server.state {
                PageLink(page: SettingsPage.words) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Who gets your words")
                        // A line each: "api.openai.com and Claude on my laptop" reads as if both were on the laptop.
                        ForEach(pairing.whoGetsWords, id: \.self) { HostName($0).font(.detail).foregroundStyle(.secondary) }
                    }
                }
                .accessibilityIdentifier("Who gets your words")
                // The server's settings may name another company since the app last asked.
                .task { await server.check() }
            }
            PageLink(page: SettingsPage.recentlyDeleted) { Text("Recently deleted") }
            WebLink("Privacy policy", destination: PrivacyPages.policy)
            WebLink("Recording other people", destination: PrivacyPages.recordingOthers)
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
private struct WebLink: View {
    let title: String
    let destination: URL

    init(_ title: String, destination: URL) {
        self.title = title
        self.destination = destination
    }

    var body: some View {
        Link(destination: destination) {
            HStack(spacing: 8) {
                Text(title).frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "arrow.up.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary).accessibilityHidden(true)
            }
            .rowHeight()
        }
        .buttonStyle(.plain)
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
