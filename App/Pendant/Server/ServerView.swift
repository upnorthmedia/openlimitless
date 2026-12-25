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
                case .refused: Label("Disconnected", systemImage: "exclamationmark.triangle")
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
                    Text("Connect this iPhone to an OpenLimitless server you run. The app also works without one.")
                }
            case .refused(let pairing):
                ConnectSections(address: pairing.address.displayName) {
                    ProblemLabel(text: "\(pairing.server.name) no longer accepts this iPhone. Connect again with a new code.")
                    Button("Forget this server") { try? server.disconnect() }
                }
            case .paired(let pairing):
                PairedSections(pairing: pairing)
            case .unreadable:
                ProblemLabel(text: "The saved connection can't be read right now.")
                Button("Try again") { Task { await server.check() } }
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
    @State private var isConfirming = false
    @State private var problem: String?

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 4) {
                Text(pairing.server.name).font(.headline)
                Text(pairing.address.displayName).font(.subheadline).foregroundStyle(.secondary).textSelection(.enabled)
            }
            switch server.reach {
            case .unknown:
                Text("Checking").font(.subheadline).foregroundStyle(.secondary)
            case .reachable:
                Label("Connected", systemImage: "checkmark").font(.subheadline).foregroundStyle(.secondary)
            case .failed(let error):
                Label(error.localizedDescription, systemImage: "exclamationmark.triangle").font(.subheadline)
                Button("Try again") { Task { await server.check() } }
            }
        }
        Section {
            Button("Disconnect", role: .destructive) { isConfirming = true }
                .confirmationDialog("Disconnect from \(pairing.server.name)?", isPresented: $isConfirming, titleVisibility: .visible) {
                    Button("Disconnect", role: .destructive, action: disconnect)
                } message: {
                    Text("Recordings on this iPhone and on the server stay. Connecting again takes a new code.")
                }
            if let problem { ProblemLabel(text: problem) }
        }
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
                .buttonStyle(.borderedProminent)
                .disabled(attempt.isRunning)
                .sheet(isPresented: $isScanning) {
                    PairingScanner { link in connect { link } }
                }
        }
        Section("Or type the address and code") {
            TextField("Address", text: $address, prompt: Text("recorder.example.com"))
                .accessibilityLabel("Address")
                .keyboardType(.URL)
                .textContentType(.URL)
            TextField("Code", text: $code)
                .keyboardType(.asciiCapable)
            Button {
                connect { PairingLink(address: try ServerAddress(address), code: code) }
            } label: {
                ConnectLabel(isRunning: attempt.isRunning)
            }
            .disabled(address.isEmpty || code.isEmpty || attempt.isRunning)
            if let problem = attempt.problem { ProblemLabel(text: problem) }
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
