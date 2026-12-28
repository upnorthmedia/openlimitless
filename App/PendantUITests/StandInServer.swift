import Foundation
import Network
import os
import XCTest

/// Answers pairing, and whatever a test adds, over real HTTP on this computer, which the simulator
/// shares, in the shapes of the server's API.
final class StandInServer: Sendable {
    enum Answer: Sendable {
        case json(String, Data)
        /// The connection closes instead.
        case nothing
    }

    private struct State {
        var listener: NWListener?
        var port = NWEndpoint.Port.any
        var isRevoked = false
        var restoreId = "r1"
        var languageModel = #"{"provider": "local"}"#
        var tools: [String] = []
        var answers: [String: @Sendable (Request) -> Answer?] = [:]
        /// The request to hold, and those of which only the start was taken in.
        var held: (line: String, goOn: [@Sendable () -> Void])?
        var requests: [String] = []
    }

    static let code = "Kx7Qw9Tb"
    private static let token = "stand-in-token"

    private let id: String
    private let queue = DispatchQueue(label: "StandInServer")
    private let state = OSAllocatedUnfairLock(initialState: State())

    /// - Parameter id: the app takes a server with another one for another server.
    init(id: String = UUID().uuidString) throws {
        self.id = id
        try listen()
    }

    deinit { stop() }

    /// Starts listening, at the same address as before.
    func listen() throws {
        let parameters = NWParameters.tcp
        parameters.requiredInterfaceType = .loopback
        parameters.allowLocalEndpointReuse = true
        let listener = try NWListener(using: parameters, on: state.withLock { $0.port })
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { return connection.cancel() }
            connection.start(queue: queue)
            receive(on: connection, after: Data())
        }
        let started = DispatchSemaphore(value: 0)
        let failure = OSAllocatedUnfairLock(initialState: NWError?.none)
        listener.stateUpdateHandler = { state in
            switch state {
            case .ready: break
            case .failed(let error): failure.withLock { $0 = error }
            default: return
            }
            listener.stateUpdateHandler = nil
            started.signal()
        }
        listener.start(queue: queue)
        started.wait()
        if let error = failure.withLock({ $0 }) { throw error }
        state.withLock {
            $0.listener = listener
            $0.port = listener.port ?? .any
        }
    }

    /// Nothing listens at the address any more.
    func stop() { state.withLock { $0.listener?.cancel() } }

    var address: String { "http://localhost:\(state.withLock { $0.port.rawValue })" }
    /// The method, path and query of every request so far.
    var requests: [String] { state.withLock { $0.requests } }

    /// A link to a moment in the recording that was opened last, whose request says how the app knows it.
    /// - Parameter page: another first page, for a recording that isn't there.
    func momentLink(at milliseconds: Int, page: Int? = nil) throws -> URL {
        let request = try XCTUnwrap(requests.last { $0.contains("/v1/transcript?") })
        let asked = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
        let key = try ["pendant_id", "storage_instance", "first_page"].map { name in
            try XCTUnwrap(asked.first { $0.name == name }?.value)
        }
        return URL(string: "wordfob://recording/\(key[0])/\(key[1])/\(page.map(String.init) ?? key[2])/\(milliseconds)/")!
    }

    /// Refuses the iPhone's token from now on.
    func revoke() { state.withLock { $0.isRevoked = true } }

    /// Changes with every restore of the server's database.
    var restoreId: String {
        get { state.withLock { $0.restoreId } }
        set { state.withLock { $0.restoreId = newValue } }
    }

    /// Names a company's model from now on, as after a change of the server's settings.
    func useModel(at host: String) { state.withLock { $0.languageModel = #"{"provider": "hosted", "host": "\#(host)"}"# } }

    /// Gives these tools a token.
    func letIn(_ tools: String...) { state.withLock { $0.tools = tools } }

    /// - Parameters:
    ///   - line: the method and path, such as `POST /v1/pages`. One that ends in `*` is for every path that starts so.
    ///   - answer: nil when there is no such thing.
    func answer(_ line: String, _ answer: @escaping @Sendable (Request) -> Answer?) { state.withLock { $0.answers[line] = answer } }

    /// For requests that only read. Gets the request's query.
    func answer(_ line: String, _ answer: @escaping @Sendable ([String: String]) -> Data?) {
        self.answer(line) { request in answer(request.query).map { .json("200 OK", $0) } }
    }

    /// Stops at the start of each such request, so that there is time to see what the app does
    /// meanwhile. The rest of a large one, with its pages, hasn't arrived.
    /// - Parameter line: the method and path, such as `POST /v1/pages`.
    func hold(_ line: String) { state.withLock { $0.held = (line, []) } }

    var isHolding: Bool { state.withLock { $0.held?.goOn.isEmpty == false } }

    /// Takes in and answers what is held so far.
    func release(andHoldMore holdsMore: Bool = false) {
        let held = state.withLock {
            let held = $0.held
            $0.held = holdsMore ? held.map { ($0.line, []) } : nil
            return held
        }
        for goOn in held?.goOn ?? [] { goOn() }
    }

    private func receive(on connection: NWConnection, after earlier: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 64 * 1024) { [weak self] data, _, isComplete, error in
            guard let self else { return connection.cancel() }
            let received = earlier + (data ?? Data())
            if earlier.isEmpty, hold(received, on: connection) { return }
            takeIn(received, on: connection, isAll: isComplete || error != nil)
        }
    }

    private func takeIn(_ received: Data, on connection: NWConnection, isAll: Bool = false) {
        if let request = Request(received) {
            answer(request, on: connection)
        } else if isAll {
            connection.cancel()
        } else {
            receive(on: connection, after: received)
        }
    }

    private func hold(_ start: Data, on connection: NWConnection) -> Bool {
        state.withLock {
            guard let line = $0.held?.line, [" ", "?"].contains(where: { start.starts(with: Data((line + $0).utf8)) }) else { return false }
            // A small request can arrive whole, and then nothing more comes to wait for.
            $0.held?.goOn.append { [weak self] in self?.takeIn(start, on: connection) }
            return true
        }
    }

    private func answer(_ request: Request, on connection: NWConnection) {
        let (state, added) = state.withLock {
            $0.requests.append(request.line)
            let answers = $0.answers
            let general = answers.keys.first { $0.hasSuffix("*") && request.path.hasPrefix($0.dropLast()) }
            return ($0, answers[request.path] ?? general.flatMap { answers[$0] })
        }
        let who = #"""
            "device": {"id": "d1", "name": "iPhone"}, "owner": {"id": "o1", "name": "Owner"},
            "server": {"id": "\#(id)", "name": "Home recorder", "restore_id": "\#(state.restoreId)", "version": "0.1.0"},
            "language_model": \#(state.languageModel), "tools": [\#(state.tools.map { #"{"name": "\#($0)"}"# }.joined(separator: ", "))]
            """#
        let answer: Answer = switch request.line {
        case "POST /v1/pair" where (request.json["code"] as? String) == Self.code:
            Self.json("201 Created", #"{"token": "\#(Self.token)", \#(who)}"#)
        case "POST /v1/pair":
            Self.json("401 Unauthorized", #"{"error": {"code": "code_invalid", "message": "This code is not valid."}}"#)
        case _ where request.token != Self.token || state.isRevoked:
            Self.json("401 Unauthorized", #"{"error": {"code": "token_invalid", "message": "This device is not signed in."}}"#)
        case "GET /v1/me":
            Self.json("200 OK", "{\(who)}")
        default:
            added?(request) ?? Self.json("404 Not Found", #"{"error": {"code": "not_found", "message": "Not found."}}"#)
        }
        guard case .json(let status, let body) = answer else { return connection.cancel() }
        let head = "HTTP/1.1 \(status)\r\nContent-Type: application/json\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n"
        connection.send(content: Data(head.utf8) + body, completion: .contentProcessed { _ in connection.cancel() })
    }

    private static func json(_ status: String, _ json: String) -> Answer { .json(status, Data(json.utf8)) }
}

struct Request {
    let line: String
    /// The line without its query.
    let path: String
    let query: [String: String]
    let token: String?
    private let body: Data

    var json: [String: Any] { ((try? JSONSerialization.jsonObject(with: body)) as? [String: Any]) ?? [:] }

    /// Nil until all of it has arrived.
    init?(_ data: Data) {
        guard let end = data.firstRange(of: Data("\r\n\r\n".utf8)) else { return nil }
        let lines = String(decoding: data[..<end.lowerBound], as: UTF8.self).components(separatedBy: "\r\n")
        func header(_ name: String) -> String? {
            lines.first { $0.lowercased().hasPrefix(name + ":") }
                .map { $0.dropFirst(name.count + 1).trimmingCharacters(in: .whitespaces) }
        }
        body = data[end.upperBound...]
        guard body.count >= Int(header("content-length") ?? "0") ?? 0 else { return nil }
        line = lines[0].split(separator: " ").prefix(2).joined(separator: " ")
        path = String(line.prefix { $0 != "?" })
        let items = URLComponents(string: String(line.split(separator: " ").last ?? ""))?.queryItems ?? []
        query = Dictionary(items.map { ($0.name, $0.value ?? "") }) { first, _ in first }
        token = header("authorization").map { String($0.dropFirst("Bearer ".count)) }
    }
}
