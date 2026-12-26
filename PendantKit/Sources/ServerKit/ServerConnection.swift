import Foundation
import Observation

/// Where the pairing, with its token, is kept. The app uses its Keychain.
public protocol PairingStorage: Sendable {
    /// Nil when nothing was saved. Throws when it can't be read now, such as before the iPhone
    /// is first unlocked after a restart.
    func load() throws -> Data?
    func save(_ data: Data) throws
    func delete() throws
}

/// The one server this iPhone is paired with, if any.
@MainActor @Observable
public final class ServerConnection {
    public struct Pairing: Codable, Equatable, Sendable {
        public let address: ServerAddress
        public fileprivate(set) var server: ServerInfo
        public fileprivate(set) var device: ServerDevice
        public fileprivate(set) var owner: ServerOwner
        /// Who gets the words, as the server said last. Nil until it has, as `tools` is.
        public fileprivate(set) var languageModel: LanguageModel?
        public fileprivate(set) var tools: [ServerTool]?
        /// The company's host that the person allowed to get their questions. It is part of the
        /// pairing, so connecting again asks again.
        public fileprivate(set) var questionsHost: String?
        /// Nil once the server has refused it.
        fileprivate var token: String?
    }

    public enum State: Equatable {
        case notPaired
        case paired(Pairing)
        /// The server stopped accepting this iPhone. Only its name and address are kept, to say so.
        case refused(Pairing)
        /// There may be a pairing, but it can't be read now.
        case unreadable
    }

    public enum Reach: Equatable {
        case unknown
        case reachable
        case failed(ServerError)
    }

    public private(set) var state = State.notPaired
    /// How the last request to the paired server went.
    public private(set) var reach = Reach.unknown

    private let storage: any PairingStorage
    private let deviceName: String
    private let appVersion: String
    private let session: URLSession

    public init(storage: any PairingStorage, deviceName: String, appVersion: String, session: URLSession = .server) {
        self.storage = storage
        self.deviceName = deviceName
        self.appVersion = appVersion
        self.session = session
        load()
    }

    /// Uses up the code. An existing pairing is replaced only once this one is saved.
    public func pair(with link: PairingLink) async throws {
        let answer = try await ServerClient(address: link.address, session: session).pair(
            PairRequest(code: link.code, deviceName: deviceName, platform: "ios", appVersion: appVersion)
        )
        let pairing = Pairing(
            address: link.address, server: answer.server, device: answer.device, owner: answer.owner,
            languageModel: answer.languageModel, tools: answer.tools, token: answer.token
        )
        do {
            try storage.save(JSONEncoder().encode(pairing))
        } catch {
            throw ServerError.notSaved
        }
        state = .paired(pairing)
        reach = .reachable
    }

    /// Forgets the server and the token.
    public func disconnect() throws {
        try storage.delete()
        state = .notPaired
        reach = .unknown
    }

    /// Asks the server whether it still accepts this iPhone, and picks up a changed name.
    /// The outcome shows in `state` and `reach`.
    public func check() async { _ = try? await refresh() }

    /// What `check` does, for a caller that can't go on without the answer.
    func refresh() async throws -> MeAnswer {
        if state == .unreadable { load() }
        guard case .paired(let asked) = state else {
            throw state == .unreadable ? ServerError.pairingUnreadable : .notPaired
        }
        let answer = try await perform { try await $0.me() }
        guard case .paired(var pairing) = state, pairing.token == asked.token else { return answer }
        pairing.server = answer.server
        pairing.device = answer.device
        pairing.owner = answer.owner
        pairing.languageModel = answer.languageModel
        pairing.tools = answer.tools
        if pairing != asked {
            state = .paired(pairing)
            // The old name is only shown until the next check, so failing to save the new one is harmless.
            try? storage.save(JSONEncoder().encode(pairing))
        }
        return answer
    }

    /// Lets questions go to the company at this host, and to no other.
    public func allowQuestions(to host: String) {
        guard case .paired(var pairing) = state else { return }
        pairing.questionsHost = host
        state = .paired(pairing)
        // Without it the person is only asked again after a restart.
        try? storage.save(JSONEncoder().encode(pairing))
    }

    /// Takes that back. Throws when it can't be saved, because the old yes would count again after a restart.
    public func stopQuestions() throws {
        guard case .paired(var pairing) = state else { return }
        pairing.questionsHost = nil
        try storage.save(JSONEncoder().encode(pairing))
        state = .paired(pairing)
    }

    /// Signs in as this iPhone. For requests that are only sent later; the rest go through `perform`.
    var client: ServerClient? {
        guard case .paired(let pairing) = state, let token = pairing.token else { return nil }
        return ServerClient(address: pairing.address, token: token, session: session)
    }

    /// Runs a request as this iPhone. When the server refuses the token, the pairing is cleared.
    public func perform<Answer: Sendable>(
        _ request: @Sendable (ServerClient) async throws -> Answer
    ) async throws -> Answer {
        if state == .unreadable { load() }
        if state == .unreadable { throw ServerError.pairingUnreadable }
        guard case .paired(let pairing) = state, let token = pairing.token, let client else { throw ServerError.notPaired }
        do {
            let answer = try await request(client)
            note(.reachable, for: token)
            return answer
        } catch let error as ServerError {
            switch error {
            case .deviceRefused: refuse(token)
            case .notReachable, .notSecure, .unexpectedAnswer, .refused(status: 500..., _, _): note(.failed(error), for: token)
            default: note(.reachable, for: token)
            }
            throw error
        }
    }

    // While a request was out, the person may have disconnected or paired again. Its outcome
    // then says nothing about the pairing there is now, so both of these compare the token.

    private func note(_ reach: Reach, for token: String) {
        if case .paired(let current) = state, current.token == token { self.reach = reach }
    }

    private func refuse(_ token: String) {
        guard case .paired(var pairing) = state, pairing.token == token else { return }
        pairing.token = nil
        do {
            try storage.save(JSONEncoder().encode(pairing))
        } catch {
            try? storage.delete()
        }
        state = .refused(pairing)
        reach = .unknown
    }

    private func load() {
        do {
            guard let data = try storage.load() else {
                state = .notPaired
                return
            }
            let pairing = try JSONDecoder().decode(Pairing.self, from: data)
            state = pairing.token == nil ? .refused(pairing) : .paired(pairing)
        } catch is DecodingError {
            state = .notPaired
        } catch {
            state = .unreadable
        }
    }
}
