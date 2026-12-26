import CryptoKit
import Foundation
import os

/// Keeps pages in place of a real server, in the shapes `docs/api` describes. It checks each hash
/// itself and shares no code with the app.
final class PageServer: Sendable {
    struct Page: Hashable, Sendable {
        let pendant: String
        let storageInstance: String
        let index: Int
        let sha256: String
    }

    enum Fault: Sendable {
        case serverError
        /// The pages are stored, and the connection drops before the answer arrives.
        case answerLost
        /// Nothing happens, as while iOS waits for a good moment to send.
        case noAnswer
        /// Another copy of the server answers, whose database was restored at another time.
        case otherCopy
    }

    private struct State {
        var restoreId = "restore-1"
        var pages: [Page: Data] = [:]
        var deleted: Set<Page> = []
        var uploads: [[Page]] = []
        var checks: [[Page]] = []
        var isAway = false
        var isRevoked = false
        var fault: @Sendable (_ upload: Int, _ pages: [Page]) -> Fault? = { _, _ in nil }
    }

    let http = StandInServer()
    private let state = OSAllocatedUnfairLock(initialState: State())
    private let id: String
    private let owner: String

    init(id: String = "server-1", owner: String = "owner-1") {
        self.id = id
        self.owner = owner
        answer("POST /v1/pair") { server, _ in
            var answer = server.identity
            answer["token"] = server.token
            return .json(201, Self.json(answer))
        }
        answer("GET /v1/me") { server, _ in .json(200, Self.json(server.identity)) }
        answer("POST /v1/pages/check") { server, request in server.check(request) }
        answer("POST /v1/pages") { server, request in server.store(request) }
    }

    var pages: [Page: Data] { state.withLock { $0.pages } }
    /// The pages of each upload that arrived, answered or not.
    var uploads: [[Page]] { state.withLock { $0.uploads } }
    /// The pages each check asked about.
    var checks: [[Page]] { state.withLock { $0.checks } }

    var isAway: Bool {
        get { state.withLock { $0.isAway } }
        set { state.withLock { $0.isAway = newValue } }
    }

    func revoke() { state.withLock { $0.isRevoked = true } }

    /// As after its database was put back from a backup made before these pages arrived.
    func restore(losing lost: some Sequence<Page> & Sendable) {
        state.withLock {
            $0.restoreId = UUID().uuidString
            for page in lost { $0.pages[page] = nil }
        }
    }

    /// As after another phone deleted the recording these pages belong to.
    func delete(_ deleted: some Sequence<Page> & Sendable) {
        state.withLock {
            for page in deleted {
                $0.deleted.insert(page)
                $0.pages[page] = nil
            }
        }
    }

    /// As after that deletion was undone. These never reached the server, or were lost with a restore.
    func undo(_ deleted: some Sequence<Page> & Sendable) {
        state.withLock { $0.deleted.subtract(deleted) }
    }

    /// - Parameter fault: what goes wrong with an upload. They are counted from 1.
    func fail(_ fault: @escaping @Sendable (_ upload: Int, _ pages: [Page]) -> Fault?) {
        state.withLock { $0.fault = fault }
    }

    private var token: String { "token-of-\(id)-\(owner)" }

    private var identity: [String: Any] {
        [
            "device": ["id": "device-\(id)-\(owner)", "name": "iPhone"], "owner": ["id": owner, "name": "Owner"],
            "server": ["id": id, "name": "Home recorder", "restore_id": state.withLock { $0.restoreId }, "version": "0.1.0"],
        ]
    }

    private func answer(_ line: String, _ answer: @escaping @Sendable (PageServer, StandInServer.Request) -> StandInServer.Answer) {
        http.answer(line, .reply { [weak self] request in
            guard let self, !isAway else { return .failure(.cannotConnectToHost) }
            if line != "POST /v1/pair", request.authorization != "Bearer \(token)" || state.withLock({ $0.isRevoked }) {
                return .json(401, Self.json(["error": ["code": "token_invalid", "message": "This device is not signed in."]]))
            }
            return answer(self, request)
        })
    }

    private func check(_ request: StandInServer.Request) -> StandInServer.Answer {
        let asked = Self.pages(in: request).map(\.page)
        return state.withLock { state in
            state.checks.append(asked)
            let deleted = asked.indices.filter { state.deleted.contains(asked[$0]) }
            let missing = asked.indices.filter { state.pages[asked[$0]] == nil && !deleted.contains($0) }
            return .json(200, Self.json(["restore_id": state.restoreId, "missing": missing, "deleted": deleted]))
        }
    }

    private func store(_ request: StandInServer.Request) -> StandInServer.Answer {
        let sent = Self.pages(in: request)
        let (count, faults) = state.withLock {
            $0.uploads.append(sent.map(\.page))
            return ($0.uploads.count, $0.fault)
        }
        let fault = faults(count, sent.map(\.page))
        if fault == .serverError { return .json(500, Data("Internal Server Error".utf8)) }
        if fault == .noAnswer { return .nothing }
        return state.withLock { state in
            let results = sent.map { page, body in
                guard SHA256.hash(data: body).map({ String(format: "%02x", $0) }).joined() == page.sha256 else {
                    return ["status": "hash_mismatch"]
                }
                if state.deleted.contains(page) { return ["status": "deleted"] }
                state.pages[page] = body
                return ["status": "stored"]
            }
            if fault == .answerLost { return .failure(.networkConnectionLost) }
            return .json(200, Self.json(["restore_id": fault == .otherCopy ? "restore-of-the-copy" : state.restoreId, "results": results]))
        }
    }

    private static func pages(in request: StandInServer.Request) -> [(page: Page, body: Data)] {
        (request.json?["pages"] as? [[String: Any]] ?? []).map {
            let page = Page(
                pendant: $0["pendant_id"] as? String ?? "", storageInstance: $0["storage_instance"] as? String ?? "",
                index: $0["page_index"] as? Int ?? -1, sha256: $0["sha256"] as? String ?? ""
            )
            return (page, Data(base64Encoded: $0["body"] as? String ?? "") ?? Data())
        }
    }

    private static func json(_ object: [String: Any]) -> Data {
        (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
    }
}
