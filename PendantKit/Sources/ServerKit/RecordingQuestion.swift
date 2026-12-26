import Foundation
import Observation

/// A question about what was said, and the server's answer to it.
@MainActor @Observable
public final class RecordingQuestion {
    public enum State: Equatable {
        case asking
        /// Never empty.
        case answered([AskAnswer.Claim])
        /// Nothing that was said answers it.
        case nothing
        case failed(ServerError)
    }

    public let text: String
    public private(set) var state = State.asking

    /// The server that was asked last.
    @ObservationIgnored private var serverID: String?
    @ObservationIgnored private var request: Task<Void, Never>?

    public init(_ text: String) { self.text = text }

    deinit { request?.cancel() }

    /// Asks, unless this server is answering or has answered already. After a failure it asks again.
    ///
    /// The request goes on until this question is let go of, not until its page is out of sight: an
    /// answer can take minutes, and a hosted model bills for each one, so none is asked for twice.
    /// - Returns: ends with the answer.
    @discardableResult
    public func ask(on connection: ServerConnection) -> Task<Void, Never> {
        let asked = connection.serverID
        if let request, serverID == asked {
            if case .failed = state {} else { return request }
        }
        request?.cancel()
        serverID = asked
        state = .asking
        let text = text
        let request = Task { [weak self] in
            let outcome: State
            do {
                let claims = try await connection.perform { try await $0.ask(text) }.claims
                outcome = claims.isEmpty ? .nothing : .answered(claims)
            } catch let error as ServerError {
                outcome = .failed(error)
            } catch {
                return // Cancelled: nobody is waiting for it any more.
            }
            guard !Task.isCancelled else { return }
            // The person may have disconnected or changed servers meanwhile. Then the next `ask` starts over.
            guard connection.serverID == asked else {
                self?.request = nil
                return
            }
            self?.state = outcome
        }
        self.request = request
        return request
    }
}
