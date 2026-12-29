import ServerKit
import SwiftUI

/// The server by its name. It opens the Server screen.
struct ServerRow: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        PageLink(page: SettingsPage.server) {
            VStack(alignment: .leading, spacing: 4) {
                Text(name)
                if case .refused = server.state { StatusLine("Needs a new code", systemImage: "exclamationmark.triangle") }
            }
        }
        .accessibilityIdentifier("Server")
    }

    private var name: String {
        switch server.state {
        case .notPaired: "Not connected"
        case .paired(let pairing), .refused(let pairing): pairing.server.name
        case .unreadable: "Server"
        }
    }
}

/// Connects this iPhone to a server, or shows the one it is connected to.
struct ServerView: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        PageList {
            switch server.state {
            case .notPaired:
                ConnectSections(address: "") {
                    Text("Connect to the server you run. Your recordings then back up to it by themselves. The app works without a server too.")
                }
            case .refused(let pairing):
                ConnectSections(address: pairing.address.displayName) {
                    ProblemLabel(text: "\(pairing.server.name) no longer accepts this iPhone. Connect again with a new code.")
                }
                Section { DisconnectButton(title: "Forget server") }
            case .paired(let pairing):
                PairedSections(pairing: pairing)
            case .unreadable:
                ProblemLabel(text: "The saved connection can't be read right now.")
                Button("Try again") { Task { await server.check() } }.font(.rowTitle)
            }
        }
        .inkBar("Server")
        .task { await server.check() }
        .refreshable { await server.check() }
    }
}

private struct PairedSections: View {
    let pairing: ServerConnection.Pairing

    @Environment(ServerConnection.self) private var server

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 4) {
                Text(pairing.server.name).font(.rowTitle)
                Text(pairing.address.displayName).font(.body.monospaced()).textSelection(.enabled).foregroundStyle(.secondary)
            }
            switch server.reach {
            case .unknown:
                Text("Checking").font(.detail).foregroundStyle(.secondary)
            case .reachable:
                Label("Connected", systemImage: "checkmark").font(.detail).foregroundStyle(.secondary)
            case .failed(let error):
                if error == .notReachable {
                    ProblemLabel(text: "Server not reachable")
                    Text(error.localizedDescription).font(.detail)
                } else {
                    ProblemLabel(text: error.localizedDescription)
                }
                Button("Try again") { Task { await server.check() } }.font(.rowTitle)
            }
        }
        Section { DisconnectButton(title: "Disconnect from server") }
    }
}

private struct DisconnectButton: View {
    let title: String

    @Environment(ServerConnection.self) private var server
    @State private var isConfirming = false
    @State private var problem: String?

    var body: some View {
        Button(title, role: .destructive) { isConfirming = true }
            .font(.rowTitle)
            .confirmationDialog("\(title)?", isPresented: $isConfirming, titleVisibility: .visible) {
                Button(title, role: .destructive, action: disconnect)
            } message: {
                Text("Recordings on this iPhone and on the server stay. Transcripts stay on the server only. Connecting again takes a new code.")
            }
        if let problem { ProblemLabel(text: problem) }
    }

    private func disconnect() {
        do {
            try server.disconnect()
        } catch {
            problem = "This iPhone couldn't forget the server. Try again."
        }
    }
}

/// Scan, or type the address and code.
private struct ConnectSections<Introduction: View>: View {
    @State var address: String
    @ViewBuilder let introduction: Introduction

    @Environment(ServerConnection.self) private var server
    @State private var code = ""
    @FocusState private var isTyping: Bool
    @State private var isScanning = false
    @State private var attempt = PairingAttempt()

    var body: some View {
        Section {
            introduction
            Button("Scan QR code") { isScanning = true }
                .filledButton()
                .disabled(attempt.isRunning)
                .sheet(isPresented: $isScanning) {
                    PairingScanner { link in connect { link } }
                }
        }
        Section {
            TextField("Address", text: $address, prompt: .prompt("recorder.example.com"))
                .accessibilityLabel("Address")
                .keyboardType(.URL)
                .textContentType(.URL)
                .font(.body.monospaced())
            TextField("Code", text: $code, prompt: .prompt("Code"))
                .keyboardType(.asciiCapable)
                .font(.body.monospaced())
            Button {
                connect { PairingLink(address: try ServerAddress(address), code: code) }
            } label: {
                ConnectLabel(isRunning: attempt.isRunning)
            }
            .disabled(address.isEmpty || code.isEmpty || attempt.isRunning)
            if let problem = attempt.problem { ProblemLabel(text: problem) }
        } header: {
            Text("Or type the address and code")
        } footer: {
            PageNote("Make a code on the computer that runs your server. Each code works once.")
        }
        .focused($isTyping)
        .autocorrectionDisabled()
        .textInputAutocapitalization(.never)
    }

    /// Not tied to this screen: a code works once, so an answer on its way must still be saved.
    private func connect(_ link: @escaping () throws -> PairingLink) {
        // The keyboard would cover the outcome.
        isTyping = false
        Task { await attempt.run(on: server, link) }
    }
}
