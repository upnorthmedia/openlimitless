import Foundation
import os
@testable import ServerKit

/// Answers a `URLSession`'s requests in place of the network. Each one has its own host name, so
/// tests can run side by side.
final class StandInServer: Sendable {
    struct Request: Sendable {
        let line: String
        let query: String?
        let authorization: String?
        let body: Data

        var json: NSDictionary? { try? JSONSerialization.jsonObject(with: body) as? NSDictionary }
    }

    enum Answer: Sendable {
        case json(Int, Data)
        case reply(@Sendable (Request) -> Answer)
        case redirect(to: String)
        /// Sent once the semaphore is signalled.
        case held(DispatchSemaphore, Int, Data)
        case failure(URLError.Code)
        /// The request stays open until the app cancels it.
        case nothing
    }

    private struct State {
        var answers: [String: Answer] = [:]
        var requests: [Request] = []
    }

    private let state = OSAllocatedUnfairLock(initialState: State())
    let host = "\(UUID().uuidString.lowercased()).example"
    let session: URLSession

    init() {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StandInProtocol.self]
        session = URLSession(configuration: configuration)
        StandInProtocol.servers.withLock { $0[host] = Weak(server: self) }
    }

    // The session isn't invalidated: a request the app starts afterwards would crash, not fail.
    deinit { StandInProtocol.servers.withLock { _ = $0.removeValue(forKey: host) } }

    var address: ServerAddress { get throws { try ServerAddress(host) } }
    var requests: [Request] { state.withLock { $0.requests } }

    /// - Parameter line: the method and path, such as `GET /v1/me`. One that ends in `*` answers every
    ///   path that starts like it and has no answer of its own.
    func answer(_ line: String, _ answer: Answer) {
        state.withLock { $0.answers[line] = answer }
    }

    func answer(_ line: String, _ status: Int = 200, example name: String) throws {
        answer(line, .json(status, try example(name)))
    }

    fileprivate func receive(_ request: Request) -> Answer {
        var answer = state.withLock {
            $0.requests.append(request)
            return $0.answers[request.line]
                ?? $0.answers.first { $0.key.last == "*" && request.line.hasPrefix($0.key.dropLast()) }?.value
                ?? .failure(.cannotConnectToHost)
        }
        while case .reply(let reply) = answer { answer = reply(request) }
        return answer
    }

    fileprivate struct Weak: @unchecked Sendable { weak var server: StandInServer? }
}

/// One of the API description's own examples, which the server's tests check against it too.
func example(_ name: String) throws -> Data {
    let repository = URL(filePath: #filePath).appending(path: "../../../..").standardized
    return try Data(contentsOf: repository.appending(path: "docs/api/examples/\(name).json"))
}

private final class StandInProtocol: URLProtocol {
    static let servers = OSAllocatedUnfairLock(initialState: [String: StandInServer.Weak]())

    override class func canInit(with request: URLRequest) -> Bool { true }
    /// A test holds an answer while it does other things, which a busy computer can stretch past
    /// the app's 15 seconds. Only a test says that a request failed, so none runs out of time here.
    override class func canonicalRequest(for request: URLRequest) -> URLRequest {
        var request = request
        request.timeoutInterval = 10 * 60
        return request
    }

    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        let received = StandInServer.Request(
            line: "\(request.httpMethod!) \(url.path)", query: url.query(percentEncoded: true),
            authorization: request.value(forHTTPHeaderField: "Authorization"), body: Self.body(of: request)
        )
        let server = Self.servers.withLock { $0[url.host()!]?.server }
        switch server?.receive(received) ?? .failure(.cannotFindHost) {
        case .json(let status, let data):
            respond(status, data)
        case .held(let semaphore, let status, let data):
            nonisolated(unsafe) let request = self
            DispatchQueue.global().async {
                semaphore.wait()
                request.respond(status, data)
            }
        case .redirect(let target):
            let response = HTTPURLResponse(url: url, statusCode: 307, httpVersion: nil, headerFields: ["Location": target])!
            var next = request
            next.url = URL(string: target)
            client?.urlProtocol(self, wasRedirectedTo: next, redirectResponse: response)
            respond(307, Data())
        case .failure(let code):
            client?.urlProtocol(self, didFailWithError: URLError(code))
        case .reply, .nothing:
            break
        }
    }

    private func respond(_ status: Int, _ data: Data) {
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }

    /// URLSession hands a protocol the body as a stream.
    private static func body(of request: URLRequest) -> Data {
        guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
        stream.open()
        defer { stream.close() }
        var body = Data()
        var buffer = [UInt8](repeating: 0, count: 64 * 1024)
        while case let count = stream.read(&buffer, maxLength: buffer.count), count > 0 { body.append(contentsOf: buffer[..<count]) }
        return body
    }
}
