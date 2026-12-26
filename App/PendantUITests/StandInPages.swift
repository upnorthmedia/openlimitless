import CryptoKit
import Foundation
import os

/// The pages a stand-in server was sent. It checks each hash itself, as `docs/api` describes.
final class StandInPages: Sendable {
    enum Fault: Sendable {
        case serverError
        /// The pages are stored, and the connection closes before the answer.
        case answerLost
        /// One page is refused, always the same one, as if its bytes were damaged.
        case mismatch
    }

    private struct State {
        var bodies: [String: Data] = [:]
        var uploads: [[String]] = []
        var checks: [[String]] = []
        var faults: [Fault] = []
        var lastingFault: Fault?
        var damaged: String?
    }

    private let state = OSAllocatedUnfairLock(initialState: State())

    init(on server: StandInServer) {
        server.answer("POST /v1/pages") { [weak self, weak server] in self?.store($0, restoreId: server?.restoreId ?? "") ?? .nothing }
        server.answer("POST /v1/pages/check") { [weak self, weak server] in self?.check($0, restoreId: server?.restoreId ?? "") ?? .nothing }
    }

    /// The hashes of the pages the server holds.
    var stored: Set<String> { state.withLock { Set($0.bodies.keys) } }
    /// The hashes in each upload and each check, answered or not.
    var uploads: [[String]] { state.withLock { $0.uploads } }
    var checks: [[String]] { state.withLock { $0.checks } }

    /// What goes wrong with the next uploads, one after another.
    func fail(next faults: Fault...) { state.withLock { $0.faults = faults } }

    /// What goes wrong with every upload until this is nil again.
    func fail(always fault: Fault?) { state.withLock { $0.lastingFault = fault } }

    func lose(_ hashes: some Sequence<String> & Sendable) {
        state.withLock { for hash in hashes { $0.bodies[hash] = nil } }
    }

    private func store(_ request: Request, restoreId: String) -> StandInServer.Answer {
        let pages = (request.json["pages"] as? [[String: Any]] ?? []).map {
            (hash: $0["sha256"] as? String ?? "", body: Data(base64Encoded: $0["body"] as? String ?? "") ?? Data())
        }
        return state.withLock { state in
            state.uploads.append(pages.map(\.hash))
            let fault = state.faults.isEmpty ? state.lastingFault : state.faults.removeFirst()
            if fault == .serverError { return .json("500 Internal Server Error", Data("Internal Server Error".utf8)) }
            if fault == .mismatch, state.damaged == nil { state.damaged = pages.first?.hash }
            let results = pages.map { page in
                let hash = SHA256.hash(data: page.body).map { String(format: "%02x", $0) }.joined()
                guard hash == page.hash, fault != .mismatch || hash != state.damaged else { return ["status": "hash_mismatch"] }
                state.bodies[hash] = page.body
                return ["status": "stored"]
            }
            return fault == .answerLost ? .nothing : Self.answer(["restore_id": restoreId, "results": results])
        }
    }

    private func check(_ request: Request, restoreId: String) -> StandInServer.Answer {
        let hashes = (request.json["pages"] as? [[String: Any]] ?? []).map { $0["sha256"] as? String ?? "" }
        return state.withLock { state in
            state.checks.append(hashes)
            return Self.answer(["restore_id": restoreId, "missing": hashes.indices.filter { state.bodies[hashes[$0]] == nil }])
        }
    }

    private static func answer(_ object: [String: Any]) -> StandInServer.Answer {
        .json("200 OK", (try? JSONSerialization.data(withJSONObject: object)) ?? Data())
    }
}
