import ServerKit
import SwiftUI

/// The way to the Server screen from Home.
struct ServerRow: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        NavigationLink {
            ServerView()
        } label: {
            LabeledContent("Server") {
                switch server.state {
                case .notPaired: Text("Not connected")
                case .paired(let pairing): Text(pairing.server.name)
                case .refused:
                    // A Label here stacks its icon above the words and makes the row three lines tall.
                    HStack(spacing: 6) {
                        Image(systemName: "exclamationmark.triangle").accessibilityHidden(true)
                        Text("Needs a new code")
                    }
                    .foregroundStyle(.primary)
                case .unreadable: EmptyView()
                }
            }
        }
    }
}

/// Connects this iPhone to a server, or shows the one it is connected to.
struct ServerView: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        List {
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
                Button("Try again") { Task { await server.check() } }.fontWeight(.semibold)
            }
        }
        .navigationTitle("Server")
        .navigationBarTitleDisplayMode(.inline)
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
                Text(pairing.server.name).font(.headline)
                Text(pairing.address.displayName).font(.body.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
            }
            switch server.reach {
            case .unknown:
                Text("Checking").font(.subheadline).foregroundStyle(.secondary)
            case .reachable:
                Label("Connected", systemImage: "checkmark").font(.subheadline).foregroundStyle(.secondary)
            case .failed(let error):
                if error == .notReachable {
                    ProblemLabel(text: "Server not reachable")
                    Text(error.localizedDescription).font(.subheadline)
                } else {
                    ProblemLabel(text: error.localizedDescription)
                }
                Button("Try again") { Task { await server.check() } }.fontWeight(.semibold)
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
            .fontWeight(.semibold)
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
            TextField("Address", text: $address, prompt: Text("recorder.example.com"))
                .accessibilityLabel("Address")
                .keyboardType(.URL)
                .textContentType(.URL)
                .font(.body.monospaced())
            TextField("Code", text: $code)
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
            Text("Make a code on the computer that runs your server. Each code works once.")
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
