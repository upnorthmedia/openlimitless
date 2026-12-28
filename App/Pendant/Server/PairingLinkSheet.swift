import ServerKit
import SwiftUI

extension View {
    /// Asks whether to connect when the button on a server's pairing page opens the app.
    func handlesPairingLinks() -> some View { modifier(PairingLinkHandler()) }
}

private struct PairingLinkHandler: ViewModifier {
    private struct Opened: Identifiable {
        let id = UUID()
        let link: Result<PairingLink, any Error>
    }

    @Environment(Extras.self) private var extras
    @Environment(SampleMode.self) private var samples
    /// Somebody who can't unlock the app can still open links, so nothing in it changes until then.
    @State private var waiting: Opened?
    @State private var opened: Opened?

    func body(content: Content) -> some View {
        content
            .onOpenURL { url in
                // `PendantApp` takes those.
                guard Extras.Wanted(url) == nil else { return }
                waiting = Opened(link: Result { try PairingLink(url.absoluteString) })
                openOnceUnlocked()
            }
            .onChange(of: extras.lock.isLocked, openOnceUnlocked)
            .sheet(item: $opened) { PairingLinkSheet(link: $0.link) }
    }

    private func openOnceUnlocked() {
        guard let link = waiting, !extras.lock.isLocked else { return }
        waiting = nil
        // A real server has no place among the samples, and they would cover the question.
        samples.leave { opened = link }
    }
}

/// Any web page can open the app with a link, so nothing is connected until the person has seen
/// the address and agreed.
private struct PairingLinkSheet: View {
    let link: Result<PairingLink, any Error>

    @Environment(ServerConnection.self) private var server
    @Environment(\.dismiss) private var dismiss
    @State private var attempt = PairingAttempt()

    var body: some View {
        NavigationStack {
            List {
                switch link {
                case .success(let link): confirmation(link)
                case .failure(let error): ProblemLabel(text: error.localizedDescription)
                }
            }
            .navigationTitle("Pairing link")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(attempt.isRunning)
                }
            }
        }
        .presentationDetents([.medium, .large])
        // The address has to be easy to read, so the screen behind it does not show through.
        .presentationBackground(Color(.systemGroupedBackground))
        .interactiveDismissDisabled(attempt.isRunning)
    }

    @ViewBuilder private func confirmation(_ link: PairingLink) -> some View {
        Section {
            Text(link.address.displayName).font(.body.monospaced()).textSelection(.enabled)
        } header: {
            Text("Address")
        } footer: {
            Text(footer)
        }
        Section {
            Button {
                Task { if await attempt.run(on: server, { link }) { dismiss() } }
            } label: {
                ConnectLabel(isRunning: attempt.isRunning)
            }
            .disabled(attempt.isRunning)
            if let problem = attempt.problem { ProblemLabel(text: problem) }
        }
    }

    private var footer: String {
        let advice = "Connect only to a server you run or trust. It's where your recordings will be backed up."
        guard case .paired(let pairing) = server.state else { return advice }
        return "\(advice) It replaces \(pairing.server.name)."
    }
}

struct ConnectLabel: View {
    let isRunning: Bool

    var body: some View {
        HStack {
            Text(isRunning ? "Connecting" : "Connect to server").fontWeight(.semibold)
            if isRunning {
                Spacer()
                ProgressView()
            }
        }
    }
}
