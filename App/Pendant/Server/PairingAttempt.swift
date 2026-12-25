import Observation
import ServerKit
import SwiftUI

/// Connecting to a server from a screen: whether it is under way and what went wrong.
@MainActor @Observable
final class PairingAttempt {
    private(set) var isRunning = false
    private(set) var problem: String?

    /// - Returns: whether the iPhone is now connected.
    @discardableResult
    func run(on server: ServerConnection, _ link: () throws -> PairingLink) async -> Bool {
        guard !isRunning else { return false }
        isRunning = true
        defer { isRunning = false }
        problem = nil
        do {
            try await server.pair(with: link())
            return true
        } catch {
            problem = error.localizedDescription
            return false
        }
    }
}

/// What went wrong. Not red, because nothing is lost while there is no server.
struct ProblemLabel: View {
    let text: String

    var body: some View {
        Label(text, systemImage: "exclamationmark.triangle").font(.subheadline).foregroundStyle(.primary)
    }
}
