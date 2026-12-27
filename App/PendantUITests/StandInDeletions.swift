import Foundation
import os

/// The deletions a stand-in server knows, answered as `docs/api` describes.
final class StandInDeletions: Sendable {
    private struct State {
        var deletions: [[String: String]] = []
        var pages: [String: ClosedRange<Int>] = [:]
    }

    private let state = OSAllocatedUnfairLock(initialState: State())

    init(on server: StandInServer) {
        server.answer("GET /v1/deletions") { [weak self, weak server] in self?.list($0, server?.restoreId ?? "") }
        server.answer("POST /v1/deletions") { [weak self, weak server] in self?.add($0, server?.restoreId ?? "") }
        server.answer("POST /v1/deletions/*") { [weak self, weak server] in self?.change($0, server?.restoreId ?? "") }
    }

    /// What became of each deletion, such as "waiting", oldest first.
    var statuses: [String] { state.withLock { $0.deletions.map { $0["status"]! } } }

    /// As after the web app deleted the recording that this iPhone deleted first, and put back.
    func deleteTheFirstOneAgain() {
        state.withLock { state in
            let first = state.deletions[0]
            let id = UUID().uuidString.lowercased()
            state.pages[id] = state.pages[first["id"]!]
            state.deletions.append(first.merging(["id": id, "status": "waiting"]) { $1 })
        }
    }

    /// As after another phone or the web app deleted these pages.
    /// - Parameter request: the app's request for a transcript, which names the pendant's storage.
    func delete(_ pages: ClosedRange<Int>, knownFrom request: String) {
        let source = Examples.query(of: request)
        delete(pages, pendant: source["pendant_id"] ?? "", storage: source["storage_instance"] ?? "")
    }

    func delete(_ pages: ClosedRange<Int>, pendant: String, storage: String) {
        let id = UUID().uuidString.lowercased()
        state.withLock { state in
            state.pages[id] = pages
            state.deletions.append(["id": id, "pendant_id": pendant, "storage_instance": storage, "status": "waiting"])
        }
    }

    /// As after another phone or the web app put back whatever is deleted.
    func putBackEverything() {
        state.withLock { state in for index in state.deletions.indices { state.deletions[index]["status"] = "undone" } }
    }

    // Everything is new to the app each time, so it also has to cope with what it knows already.
    private func list(_ request: Request, _ restoreId: String) -> StandInServer.Answer {
        state.withLock { state in
            Self.answer([
                "restore_id": restoreId, "backups": "none", "deletions": state.deletions.map { Self.json($0, state) },
                "next_after": "0", "more": false,
            ])
        }
    }

    private func add(_ request: Request, _ restoreId: String) -> StandInServer.Answer? {
        let sent = request.json
        guard let id = sent["id"] as? String, let first = sent["first_page"] as? Int, let last = sent["last_page"] as? Int else { return nil }
        let deletion = [
            "id": id, "pendant_id": sent["pendant_id"] as? String ?? "", "storage_instance": sent["storage_instance"] as? String ?? "",
            "status": "waiting",
        ]
        return state.withLock { state in
            if state.pages[id] == nil {
                state.pages[id] = first...last
                state.deletions.append(deletion)
            }
            return Self.answer(id, restoreId, state)
        }
    }

    private func change(_ request: Request, _ restoreId: String) -> StandInServer.Answer? {
        let parts = request.path.split(separator: "/").map(String.init)
        return state.withLock { state in
            guard let index = state.deletions.firstIndex(where: { $0["id"] == parts[3] }) else { return nil }
            state.deletions[index]["status"] = parts[4] == "undo" ? "undone" : "erased"
            return Self.answer(parts[3], restoreId, state)
        }
    }

    private static func answer(_ id: String, _ restoreId: String, _ state: State) -> StandInServer.Answer? {
        state.deletions.first { $0["id"] == id }.map { answer(["restore_id": restoreId, "deletion": json($0, state)]) }
    }

    private static func json(_ deletion: [String: String], _ state: State) -> [String: Any] {
        let pages = state.pages[deletion["id"]!]!, isUndone = deletion["status"] == "undone"
        let left = deletion["status"] == "waiting" ? 30 * 86400 : nil
        return (deletion as [String: Any]).merging([
            "first_page": pages.lowerBound, "last_page": pages.upperBound, "scope": "all", "reason": "person",
            "asked_at": Date.now.ISO8601Format(), "asked_by": NSNull(),
            "erase_after": (Date.now + TimeInterval(left ?? 0)).ISO8601Format(), "seconds_to_undo": left ?? NSNull(),
            "erased_at": NSNull(), "undone_at": isUndone ? Date.now.ISO8601Format() : NSNull(), "in_backups_until": NSNull(),
        ]) { $1 }
    }

    private static func answer(_ object: [String: Any]) -> StandInServer.Answer {
        .json("200 OK", (try? JSONSerialization.data(withJSONObject: object)) ?? Data())
    }
}
