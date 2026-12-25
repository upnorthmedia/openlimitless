import Foundation
import Network
import os

/// Answers pairing, and whatever a test adds, over real HTTP on this computer, which the simulator shares, in the shapes of
/// the server's API.
final class StandInServer: Sendable {
    /// Gets the request's query. Nil answers that there is no such thing.
    typealias Answer = @Sendable ([String: String]) -> Data?

    private struct State {
        var isRevoked = false
        var answers: [String: Answer] = [:]
        var requests: [String] = []
    }

    static let code = "Kx7Qw9Tb"
    private static let token = "stand-in-token"

    private let listener: NWListener
    private let queue = DispatchQueue(label: "StandInServer")
    private let state = OSAllocatedUnfairLock(initialState: State())

    private let id: String

    init(id: String = "s1") async throws {
        self.id = id
        let parameters = NWParameters.tcp
        parameters.requiredInterfaceType = .loopback
        listener = try NWListener(using: parameters)
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { return connection.cancel() }
            connection.start(queue: queue)
            receive(on: connection, after: Data())
        }
        try await withCheckedThrowingContinuation { (started: CheckedContinuation<Void, any Error>) in
            listener.stateUpdateHandler = { [listener] state in
                switch state {
                case .ready: started.resume()
                case .failed(let error): started.resume(throwing: error)
                default: return
                }
                listener.stateUpdateHandler = nil
            }
            listener.start(queue: queue)
        }
    }

    deinit { listener.cancel() }

    var address: String { "http://localhost:\(listener.port!.rawValue)" }
    /// The method, path and query of every request so far.
    var requests: [String] { state.withLock { $0.requests } }

    /// Refuses the iPhone's token from now on.
    func revoke() { state.withLock { $0.isRevoked = true } }

    /// - Parameter line: the method and path, such as `GET /v1/search`.
    func answer(_ line: String, _ answer: @escaping Answer) { state.withLock { $0.answers[line] = answer } }

    /// Nothing listens at the address any more.
    func stop() { listener.cancel() }

    private func receive(on connection: NWConnection, after earlier: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 64 * 1024) { [weak self] data, _, isComplete, error in
            guard let self else { return connection.cancel() }
            let received = earlier + (data ?? Data())
            if let request = Request(received) {
                connection.send(content: answer(to: request), completion: .contentProcessed { _ in connection.cancel() })
            } else if isComplete || error != nil {
                connection.cancel()
            } else {
                receive(on: connection, after: received)
            }
        }
    }

    private func answer(to request: Request) -> Data {
        let (isRevoked, added) = state.withLock {
            $0.requests.append(request.line)
            return ($0.isRevoked, $0.answers[request.path])
        }
        let who = #"""
            "device": {"id": "d1", "name": "iPhone"}, "owner": {"id": "o1", "name": "Owner"},
            "server": {"id": "\#(id)", "name": "Home recorder", "restore_id": "r1", "version": "0.1.0"}
            """#
        return switch request.line {
        case "POST /v1/pair" where request.code == Self.code:
            Self.response("201 Created", #"{"token": "\#(Self.token)", \#(who)}"#)
        case "POST /v1/pair":
            Self.response("401 Unauthorized", #"{"error": {"code": "code_invalid", "message": "This code is not valid."}}"#)
        case "GET /v1/me" where request.token == Self.token && !isRevoked:
            Self.response("200 OK", "{\(who)}")
        case _ where request.token != Self.token || isRevoked:
            Self.response("401 Unauthorized", #"{"error": {"code": "token_invalid", "message": "This device is not signed in."}}"#)
        default:
            if let found = added?(request.query) {
                Self.response("200 OK", String(decoding: found, as: UTF8.self))
            } else {
                Self.response("404 Not Found", #"{"error": {"code": "not_found", "message": "Not found."}}"#)
            }
        }
    }

    private static func response(_ status: String, _ json: String) -> Data {
        Data("HTTP/1.1 \(status)\r\nContent-Type: application/json\r\nContent-Length: \(json.utf8.count)\r\nConnection: close\r\n\r\n\(json)".utf8)
    }
}

private struct Request {
    let line: String
    /// The line without its query.
    let path: String
    let query: [String: String]
    let token: String?
    /// The pairing code in the body.
    let code: String?

    /// Nil until all of it has arrived.
    init?(_ data: Data) {
        guard let end = data.firstRange(of: Data("\r\n\r\n".utf8)) else { return nil }
        let lines = String(decoding: data[..<end.lowerBound], as: UTF8.self).components(separatedBy: "\r\n")
        func header(_ name: String) -> String? {
            lines.first { $0.lowercased().hasPrefix(name + ":") }
                .map { $0.dropFirst(name.count + 1).trimmingCharacters(in: .whitespaces) }
        }
        let body = data[end.upperBound...]
        guard body.count >= Int(header("content-length") ?? "0") ?? 0 else { return nil }
        line = lines[0].split(separator: " ").prefix(2).joined(separator: " ")
        path = String(line.prefix { $0 != "?" })
        let items = URLComponents(string: String(line.split(separator: " ").last ?? ""))?.queryItems ?? []
        query = Dictionary(items.map { ($0.name, $0.value ?? "") }) { first, _ in first }
        token = header("authorization").map { String($0.dropFirst("Bearer ".count)) }
        code = ((try? JSONSerialization.jsonObject(with: body)) as? [String: Any])?["code"] as? String
    }
}
