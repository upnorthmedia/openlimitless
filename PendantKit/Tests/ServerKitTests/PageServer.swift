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

    /// A recording somebody deleted, as the server lists it.
    struct Deletion: Sendable {
        let id: String
        let pendant: String
        let storageInstance: String
        let pages: ClosedRange<Int>
        var status = "waiting"
        /// Both by the server's clock.
        var askedAt = Date.now
        var eraseAfter = Date.now + 30 * 24 * 60 * 60
        var undoneAt: Date?
        /// When it last changed. The list is in this order.
        var change = 0

        func holds(_ page: Page) -> Bool {
            status != "undone" && page.pendant == pendant && page.storageInstance == storageInstance && pages.contains(page.index)
        }
    }

    private struct State {
        var deletions: [Deletion] = []
        var lastChange = 0
        /// What was erased, which a backup from before still has.
        var erased: [Page: Data] = [:]

        mutating func change(_ index: Int, to status: String) {
            lastChange += 1
            deletions[index].change = lastChange
            deletions[index].status = status
            if status == "undone" { deletions[index].undoneAt = .now + ahead } else { deletions[index].eraseAfter = .now + ahead }
        }
        var restoreId = "restore-1"
        var pages: [Page: Data] = [:]
        var deleted: Set<Page> = []
        var uploads: [[Page]] = []
        var checks: [[Page]] = []
        var isAway = false
        /// How far its clock is ahead.
        var ahead: TimeInterval = 0
        /// How many times the list of deletions is answered before the link drops. Nil for always.
        var listsLeft: Int?
        /// Whether it reads and says what is left of the time to undo a deletion. One before that counts from
        /// when it hears.
        var readsTimeLeft = true
        var isRevoked = false
        /// Each pairing makes the phone a new device.
        var pairings = 0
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
            server.state.withLock { $0.pairings += 1 }
            var answer = server.identity
            answer["token"] = server.token
            return .json(201, Self.json(answer))
        }
        answer("GET /v1/me") { server, _ in .json(200, Self.json(server.identity)) }
        answer("POST /v1/pages/check") { server, request in server.check(request) }
        answer("POST /v1/pages") { server, request in server.store(request) }
        answer("GET /v1/deletions") { server, request in server.list(request) }
        answer("POST /v1/deletions") { server, request in server.delete(request) }
        answer("POST /v1/deletions/*") { server, request in server.changeDeletion(request) }
    }

    /// What it keeps and shows, without what is deleted.
    var pages: [Page: Data] {
        state.withLock { state in state.pages.filter { page, _ in !state.deletions.contains { $0.holds(page) } } }
    }
    /// Everything ever deleted, oldest first.
    var deletions: [Deletion] { state.withLock { $0.deletions } }
    /// The deletion requests that arrived, such as `POST /v1/deletions/*/undo`, without the ids.
    var deletionRequests: [String] {
        http.requests.map(\.line).filter { $0.hasPrefix("POST /v1/deletions") }.map {
            $0.replacing(/deletions\/[^\/]+/, with: "deletions/*")
        }
    }
    /// The pages of each upload that arrived, answered or not.
    var uploads: [[Page]] { state.withLock { $0.uploads } }
    /// The pages each check asked about.
    var checks: [[Page]] { state.withLock { $0.checks } }

    var isAway: Bool {
        get { state.withLock { $0.isAway } }
        set { state.withLock { $0.isAway = newValue } }
    }

    var ahead: TimeInterval {
        get { state.withLock { $0.ahead } }
        set { state.withLock { $0.ahead = newValue } }
    }

    var listsLeft: Int? {
        get { state.withLock { $0.listsLeft } }
        set { state.withLock { $0.listsLeft = newValue } }
    }

    var readsTimeLeft: Bool {
        get { state.withLock { $0.readsTimeLeft } }
        set { state.withLock { $0.readsTimeLeft = newValue } }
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

    /// As after another phone deleted this recording.
    func deleteElsewhere(_ pages: ClosedRange<Int>, id: String = UUID().uuidString.lowercased()) -> String {
        state.withLock { Self.insert(Deletion(id: id, pendant: "81", storageInstance: "7", pages: pages), in: &$0) }
        return id
    }

    /// As after another phone, or the web app, did `undo` or `erase` with it.
    func changeElsewhere(_ id: String, _ what: String) {
        _ = state.withLock { Self.change(id, what, in: &$0) }
    }

    /// As after its database was put back from a backup made before anything was deleted.
    func restoreFromBeforeDeletions() {
        state.withLock {
            $0.restoreId = UUID().uuidString
            $0.deletions = []
            $0.pages.merge($0.erased) { $1 }
        }
    }

    /// - Parameter fault: what goes wrong with an upload. They are counted from 1.
    func fail(_ fault: @escaping @Sendable (_ upload: Int, _ pages: [Page]) -> Fault?) {
        state.withLock { $0.fault = fault }
    }

    private var token: String { "token-of-\(id)-\(owner)" }

    private var identity: [String: Any] {
        [
            "device": ["id": "device-\(id)-\(owner)-\(state.withLock { $0.pairings })", "name": "iPhone"], "owner": ["id": owner, "name": "Owner"],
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
            let deleted = asked.indices.filter { index in
                state.deleted.contains(asked[index]) || state.deletions.contains { $0.holds(asked[index]) }
            }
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
                if state.deleted.contains(page) || state.deletions.contains(where: { $0.holds(page) }) { return ["status": "deleted"] }
                state.pages[page] = body
                return ["status": "stored"]
            }
            if fault == .answerLost { return .failure(.networkConnectionLost) }
            return .json(200, Self.json(["restore_id": fault == .otherCopy ? "restore-of-the-copy" : state.restoreId, "results": results]))
        }
    }

    // MARK: Deleting

    private func list(_ request: StandInServer.Request) -> StandInServer.Answer {
        let after = request.query.flatMap { $0.split(separator: "=").last }.flatMap { Int($0) } ?? 0
        return state.withLock { state in
            if state.listsLeft == 0 { return .failure(.networkConnectionLost) }
            state.listsLeft = state.listsLeft.map { $0 - 1 }
            // Two at a time, so that the app has to ask again.
            let changed = state.deletions.filter { $0.change > after }.sorted { $0.change < $1.change }
            let page = changed.prefix(2)
            return .json(200, Self.json([
                "restore_id": state.restoreId, "backups": "ok", "deletions": page.map { Self.json($0, state) },
                "next_after": String(page.last?.change ?? after), "more": changed.count > page.count,
            ]))
        }
    }

    private func delete(_ request: StandInServer.Request) -> StandInServer.Answer {
        guard let body = request.json, let id = body["id"] as? String, let pendant = body["pendant_id"] as? String,
              let instance = body["storage_instance"] as? String, let first = body["first_page"] as? Int, let last = body["last_page"] as? Int
        else { return .json(422, Self.error("invalid_request")) }
        let left = body["seconds_to_undo"] as? Int
        return state.withLock { state in
            if !state.deletions.contains(where: { $0.id == id }) {
                var deletion = Deletion(id: id, pendant: pendant, storageInstance: instance, pages: first...last)
                if state.readsTimeLeft, let left { deletion.eraseAfter = .now + Double(left) }
                Self.insert(deletion, in: &state)
            }
            return Self.answer(id, state)
        }
    }

    private func changeDeletion(_ request: StandInServer.Request) -> StandInServer.Answer {
        let parts = request.line.split(separator: "/")
        guard parts.count == 5 else { return .json(404, Self.error("not_found")) }
        return state.withLock { state in
            switch Self.change(String(parts[3]), String(parts[4]), in: &state) {
            case nil: Self.answer(String(parts[3]), state)
            case "not_found"?: .json(404, Self.error("not_found"))
            case let code?: .json(409, Self.error(code))
            }
        }
    }

    private static func insert(_ deletion: Deletion, in state: inout State) {
        state.lastChange += 1
        state.deletions.append(deletion)
        state.deletions[state.deletions.count - 1].change = state.lastChange
        state.deletions[state.deletions.count - 1].askedAt += state.ahead
        state.deletions[state.deletions.count - 1].eraseAfter += state.ahead
    }

    /// - Returns: the code of why not.
    private static func change(_ id: String, _ what: String, in state: inout State) -> String? {
        guard let index = state.deletions.firstIndex(where: { $0.id == id }) else { return "not_found" }
        let deletion = state.deletions[index]
        switch (what, deletion.status) {
        case ("undo", "waiting"):
            // Theirs is undone too when several deleted the same recording.
            for other in state.deletions.indices where state.deletions[other].status == "waiting"
                && state.deletions[other].pages.overlaps(deletion.pages) { state.change(other, to: "undone") }
        case ("undo", "erased"): return "too_late"
        case ("erase", "waiting"):
            state.change(index, to: "erased")
            for (page, body) in state.pages where deletion.holds(page) {
                state.erased[page] = body
                state.pages[page] = nil
            }
        case ("erase", "undone"): return "undone"
        default: break
        }
        return nil
    }

    private static func answer(_ id: String, _ state: State) -> StandInServer.Answer {
        .json(200, json(["restore_id": state.restoreId, "deletion": json(state.deletions.first { $0.id == id }!, state)]))
    }

    private static func json(_ deletion: Deletion, _ state: State) -> [String: Any] {
        let left = deletion.eraseAfter.timeIntervalSince(.now + state.ahead).rounded(.up)
        let said: [String: Any] = state.readsTimeLeft ? ["seconds_to_undo": deletion.status == "waiting" ? Int(left) : NSNull()] : [:]
        return said.merging([
            "id": deletion.id, "pendant_id": deletion.pendant, "storage_instance": deletion.storageInstance,
            "first_page": deletion.pages.lowerBound, "last_page": deletion.pages.upperBound, "scope": "all", "reason": "person",
            "status": deletion.status, "asked_at": deletion.askedAt.ISO8601Format(), "asked_by": NSNull(),
            "erase_after": deletion.eraseAfter.ISO8601Format(), "erased_at": NSNull(),
            "undone_at": deletion.undoneAt.map { $0.ISO8601Format() } ?? NSNull(), "in_backups_until": NSNull(),
        ]) { $1 }
    }

    private static func error(_ code: String) -> Data { json(["error": ["code": code, "message": "No."]]) }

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
