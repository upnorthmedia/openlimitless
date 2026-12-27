import Foundation
import Observation

/// A question about what was said, and the server's answer to it.
@MainActor @Observable
public final class RecordingQuestion {
    public enum State: Equatable {
        case asking
        /// The server would send it to the company at this host, which the person hasn't allowed.
        /// Nothing was sent.
        case needsPermission(host: String)
        /// Never empty.
        case answered([AskAnswer.Claim])
        /// Nothing that was said answers it.
        case nothing
        case failed(ServerError)
    }

    public let text: String
    public private(set) var state = State.asking
    /// What the server has to say about how it looked. Without an answer it can be the reason.
    public private(set) var notice: String?

    /// The server that was asked last.
    @ObservationIgnored private var serverID: String?
    @ObservationIgnored private var request: Task<Void, Never>?

    public init(_ text: String) { self.text = text }

    deinit { request?.cancel() }

    /// Asks, unless this server is answering or has answered already. After a failure it asks again.
    /// It first finds out who would get the question. A company that `allowQuestions` wasn't called
    /// for gets nothing, and the state says which one, so that `ask` can be called again after a yes.
    ///
    /// The request goes on until this question is let go of, not until its page is out of sight: an
    /// answer can take minutes, and a hosted model bills for each one, so none is asked for twice.
    /// - Returns: ends with the answer.
    @discardableResult
    public func ask(on connection: ServerConnection) -> Task<Void, Never> {
        let asked = connection.serverID
        if let request, serverID == asked {
            switch state {
            case .failed, .needsPermission: break
            case .asking, .answered, .nothing: return request
            }
        }
        request?.cancel()
        serverID = asked
        // While the same company still needs a yes, the page goes on asking for it.
        if case .needsPermission(let host) = state, connection.questionsHost != host {} else { state = .asking }
        notice = nil
        let text = text
        let request = Task { [weak self] in
            let outcome: State
            var notice: String?
            do {
                let company = try await connection.refresh().hostThatGetsWords()
                // Without this check, a server the person changed to meanwhile would be sent the question.
                try Task.checkCancellation()
                if connection.serverID != asked {
                    self?.request = nil
                    return
                }
                if let company, connection.questionsHost != company {
                    outcome = .needsPermission(host: company)
                } else {
                    self?.state = .asking
                    let answer = try await connection.perform { try await $0.ask(text) }
                    outcome = answer.claims.isEmpty ? .nothing : .answered(answer.claims)
                    notice = answer.notice
                }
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
            self?.notice = notice
            self?.state = outcome
        }
        self.request = request
        return request
    }
}

private extension ServerConnection {
    var questionsHost: String? { if case .paired(let pairing) = state { pairing.questionsHost } else { nil } }
}

private extension MeAnswer {
    /// Nil when no company does.
    func hostThatGetsWords() throws -> String? {
        guard let languageModel else { throw ServerError.doesNotSayWhoGetsWords }
        guard languageModel.provider == .hosted else { return nil }
        guard let host = languageModel.host else { throw ServerError.doesNotSayWhoGetsWords }
        return host
    }
}
