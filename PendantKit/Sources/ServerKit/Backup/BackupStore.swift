import Foundation
import PendantKit
import SQLite3

/// Page numbers, kept apart by the pendant storage they belong to.
struct PageSet: Equatable, Sendable {
    private var pages: [PageStore.Source: IndexSet] = [:]

    var isEmpty: Bool { pages.isEmpty }

    mutating func insert(_ index: Int, from source: PageStore.Source) {
        pages[source, default: []].insert(index)
    }

    mutating func formUnion(_ other: PageSet) {
        pages.merge(other.pages) { $0.union($1) }
    }

    func overlaps(_ recording: Recording) -> Bool {
        pages[recording.source]?.intersects(integersIn: recording.pages) ?? false
    }
}

/// Reads the pages waiting to be backed up and keeps what the server confirmed.
///
/// The page database belongs to `PageStore`, whose proof decides what a pendant may free. This
/// has its own connection to it, which can only read, and writes to a file of its own.
actor BackupStore {
    /// The server's database was restored since the last answer, so nothing it confirmed counts.
    struct ServerRestored: Error {}
    /// The person paired with another server, or as someone else, while the answer was on its way.
    struct OtherHolder: Error {}

    struct Snapshot: Equatable, Sendable {
        let holder: BackupLedger.Holder?
        let confirmedAt: Date?
        /// Saved pages the server hasn't confirmed.
        let pending: PageSet
        let pendingRows: Int
        let confirmedRows: Int
    }

    struct Batch: Sendable {
        let rows: IndexSet
        /// In the order of `rows`.
        let pages: [PageUpload]

        var places: PageSet {
            pages.reduce(into: PageSet()) {
                $0.insert($1.key.pageIndex, from: .init(deviceID: $1.key.pendantId, storageInstance: $1.key.storageInstance))
            }
        }
    }

    struct Question: Sendable {
        let rows: IndexSet
        /// In the order of `rows`.
        let keys: [PageKey]
    }

    /// Keeps a request under 1 MB of JSON, which is all that nginx passes on unless told otherwise.
    static let maximumBodyBytes = 640 * 1024

    private struct Place {
        let row: Int
        let source: PageStore.Source
        let index: Int
    }

    private let pagesURL: URL
    private let ledgerURL: URL
    private var files: (pages: SQLiteFile, ledger: SQLiteFile)?
    private var ledger = BackupLedger()
    /// Saved pages up to `lastSeenRow` that aren't confirmed.
    private var unconfirmed: [Place] = []
    private var lastSeenRow = 0
    /// The page database's count of deletions, undone ones and erased pages, as of `unconfirmed`.
    private var seenChanges = 0
    /// Rows the server is being asked about, until an upload that has them is answered. A check answered
    /// after that may be the older of the two, so those are asked about again.
    private var awaited = IndexSet()

    init(pages: URL, ledger: URL) {
        pagesURL = pages
        ledgerURL = ledger
    }

    // MARK: - Reading

    func snapshot() throws -> Snapshot {
        let pages = try open()
        try followDeletions()
        for range in IndexSet(integersIn: lastSeenRow + 1..<Int.max).subtracting(ledger.confirmed).rangeView {
            try pages.run(
                "SELECT row, device_id, storage_instance, page_index FROM shown_page WHERE row BETWEEN ? AND ? ORDER BY row",
                [.integer(range.lowerBound), .integer(range.upperBound - 1)]
            ) {
                unconfirmed.append(Place(row: $0.integer(0), source: Self.source($0), index: $0.integer(3)))
                return true
            }
        }
        lastSeenRow = max(lastSeenRow, unconfirmed.last?.row ?? 0, ledger.confirmed.last ?? 0)
        return Snapshot(
            holder: ledger.holder, confirmedAt: ledger.confirmedAt,
            pending: unconfirmed.reduce(into: PageSet()) { $0.insert($1.index, from: $1.source) },
            pendingRows: unconfirmed.count, confirmedRows: ledger.confirmed.count
        )
    }

    /// Forgets what was confirmed of pages that were deleted or erased. One that is put back is sent
    /// again, because the server may have erased it meanwhile.
    private func followDeletions() throws {
        guard let files else { return }
        let changes = try Self.changes(in: files.pages)
        guard changes != seenChanges else { return }
        let shown = try Self.shown(IndexSet(integersIn: 1..<Int.max), in: files.pages)
        try change { $0.keep(only: shown) }
        unconfirmed = []
        lastSeenRow = 0
        seenChanges = changes
    }

    private static func changes(in pages: SQLiteFile) throws -> Int {
        var changes = 0
        try pages.run("SELECT changes FROM page_row") { changes = $0.integer(0); return false }
        return changes
    }

    /// Those of the rows whose pages nobody has deleted or erased.
    private static func shown(_ rows: IndexSet, in pages: SQLiteFile) throws -> IndexSet {
        var shown = IndexSet()
        for range in rows.rangeView {
            try pages.run("SELECT row FROM shown_page WHERE row BETWEEN ? AND ?", [.integer(range.lowerBound), .integer(range.upperBound - 1)]) {
                shown.insert($0.integer(0))
                return true
            }
        }
        return shown
    }

    /// Whether an upload of these rows holds a page that was deleted since.
    func hasDeleted(_ rows: IndexSet) throws -> Bool {
        try Self.shown(rows, in: try open()) != rows
    }

    /// The oldest pages to ask about before they count as confirmed again. Nil when there are none.
    func nextQuestion() throws -> Question? {
        _ = try open()
        let question = try question(about: ledger.doubted)
        if question == nil, !ledger.doubted.isEmpty {
            // They belonged to a page database this phone no longer has.
            try change { $0.stopDoubting($0.doubted) }
        }
        return question
    }

    /// Whether what was deleted still is. Someone can undo that, and then this phone may have the only copy.
    func deletedPages() throws -> [Question] {
        _ = try open()
        var questions: [Question] = []
        var left = ledger.deleted
        while let question = try question(about: left), let last = question.rows.last {
            questions.append(question)
            left.remove(integersIn: 0...last)
        }
        return questions
    }

    private func question(about asked: IndexSet) throws -> Question? {
        let pages = try open()
        var rows = IndexSet()
        var keys: [PageKey] = []
        for range in asked.rangeView where keys.count < ServerClient.maximumPagesPerCheck {
            try pages.run(
                """
                SELECT row, device_id, storage_instance, page_index, sha256 FROM shown_page
                WHERE row BETWEEN ? AND ? ORDER BY row LIMIT ?
                """,
                [.integer(range.lowerBound), .integer(range.upperBound - 1), .integer(ServerClient.maximumPagesPerCheck - keys.count)]
            ) {
                rows.insert($0.integer(0))
                keys.append(Self.key($0))
                return true
            }
        }
        awaited.formUnion(rows)
        return keys.isEmpty ? nil : Question(rows: rows, keys: keys)
    }

    /// The oldest pages to send. Nil when there are none.
    /// - Parameter skipped: rows already on their way.
    func nextBatch(skipping skipped: IndexSet = []) throws -> Batch? {
        let done = ledger.confirmed.union(ledger.doubted).union(ledger.refused).union(ledger.deleted).union(skipped)
        return try batch(of: IndexSet(integersIn: 1..<Int.max).subtracting(done))
    }

    /// A few of the pages the server refused twice, each by itself, so that one can't fail another.
    /// They may be good by now: a sync can repair a page, and a server can be repaired. Which ones
    /// is left to chance, so that pages which stay bad can't hide one that is good.
    func refusedPages() throws -> [Batch] {
        try ledger.refused.shuffled().prefix(8).compactMap { try batch(of: IndexSet(integer: $0)) }
    }

    /// Always read from disk: a page may have been repaired since it was last sent.
    private func batch(of candidates: IndexSet) throws -> Batch? {
        let file = try open()
        var rows = IndexSet()
        var pages: [PageUpload] = []
        var bytes = 0
        var isFull = false
        for range in candidates.rangeView where !isFull {
            try file.run(
                """
                SELECT row, device_id, storage_instance, page_index, sha256, body, session, run FROM shown_page
                WHERE row BETWEEN ? AND ? ORDER BY row
                """,
                [.integer(range.lowerBound), .integer(range.upperBound - 1)]
            ) {
                let body = $0.blob(5)
                bytes += body.count
                isFull = pages.count == ServerClient.maximumPagesPerUpload || !pages.isEmpty && bytes > Self.maximumBodyBytes
                guard !isFull else { return false }
                rows.insert($0.integer(0))
                pages.append(PageUpload(key: Self.key($0), body: body, session: $0.integer(6), run: $0.integer(7)))
                return true
            }
        }
        return pages.isEmpty ? nil : Batch(rows: rows, pages: pages)
    }

    // MARK: - Keeping answers

    func adopt(_ holder: BackupLedger.Holder) throws {
        _ = try open()
        guard holder != ledger.holder else { return }
        try change { $0.adopt(holder) }
    }

    func record(_ answer: PagesCheckAnswer, to question: Question, from sender: BackupLedger.Holder) throws {
        try confirm(sender, restoreId: answer.restoreId)
        let rows = Array(question.rows)
        let deleted = answer.deleted ?? []
        guard (answer.missing + deleted).allSatisfy(rows.indices.contains) else { throw ServerError.unexpectedAnswer(status: 200) }
        let notHeld = IndexSet((answer.missing + deleted).map { rows[$0] })
        let settled = try Self.shown(question.rows.intersection(awaited), in: try open())
        awaited.subtract(question.rows)
        try change {
            $0.stopDoubting(settled)
            $0.confirm(settled.subtracting(notHeld), at: .now)
            $0.setAside(settled.intersection(IndexSet(deleted.map { rows[$0] })))
        }
    }

    /// Confirms the rows if the server stored every one of them that nobody deleted, and otherwise none.
    /// - Returns: whether it did.
    @discardableResult
    func record(_ answer: PagesUploadAnswer, to rows: IndexSet, from sender: BackupLedger.Holder) throws -> Bool {
        try confirm(sender, restoreId: answer.restoreId)
        guard answer.results.count == rows.count else { throw ServerError.unexpectedAnswer(status: 200) }
        // What was deleted here meanwhile is nothing to keep an answer for.
        let shown = try Self.shown(rows, in: try open())
        let deleted = IndexSet(zip(rows, answer.results).filter { $1.status == .deleted }.map(\.0))
        let refused = IndexSet(zip(rows, answer.results).filter { $1.status != .stored }.map(\.0)).subtracting(deleted)
        awaited.subtract(rows)
        try change {
            $0.setAside(deleted.intersection(shown))
            if refused.isEmpty { $0.confirm(shown.subtracting(deleted), at: .now) } else { $0.refuse(refused.intersection(shown)) }
        }
        return refused.isEmpty
    }

    /// An answer counts only for the server and owner it was asked of, as that server is now.
    private func confirm(_ sender: BackupLedger.Holder, restoreId: String) throws {
        _ = try open()
        guard let holder = ledger.holder, holder.serverId == sender.serverId, holder.ownerId == sender.ownerId else { throw OtherHolder() }
        guard holder.restoreId != restoreId else { return }
        try change { $0.adopt(.init(serverId: holder.serverId, ownerId: holder.ownerId, restoreId: restoreId)) }
        throw ServerRestored()
    }

    private func change(_ edit: (inout BackupLedger) -> Void) throws {
        guard let files else { return }
        var changed = ledger
        edit(&changed)
        if let last = changed.confirmed.last, last != changed.anchor?.row {
            changed.anchor = try Self.hash(ofRow: last, in: files.pages).map { .init(row: last, sha256: $0) }
        }
        // One row holds everything, so its parts can't disagree after a crash.
        try files.ledger.run("INSERT OR REPLACE INTO ledger VALUES (1, ?)", [.blob(try JSONEncoder().encode(changed))])
        if changed.confirmed.isSuperset(of: ledger.confirmed) {
            unconfirmed.removeAll { changed.confirmed.contains($0.row) }
        } else {
            unconfirmed = []
            lastSeenRow = 0
        }
        ledger = changed
    }

    // MARK: - Files

    /// Opened when first needed, and again after a failure: iOS can start the app before the phone
    /// is unlocked, when neither file can be read.
    private func open() throws -> SQLiteFile {
        if let files { return files.pages }
        let pages = try SQLiteFile(pagesURL, readOnly: true)
        let file: SQLiteFile
        do {
            file = try Self.openLedger(ledgerURL)
        } catch let error as SQLiteError where [SQLITE_NOTADB, SQLITE_CORRUPT].contains(error.code) {
            // Only what the server confirmed is lost with it, and the server can be asked again.
            try FileManager.default.removeItem(at: ledgerURL)
            // SQLite would replay the old file's journal into the new one.
            try? FileManager.default.removeItem(atPath: ledgerURL.path + "-journal")
            file = try Self.openLedger(ledgerURL)
        }
        var saved: Data?
        try file.run("SELECT state FROM ledger") { saved = $0.blob(0); return false }
        ledger = saved.flatMap { try? JSONDecoder().decode(BackupLedger.self, from: $0) } ?? BackupLedger()
        files = (pages, file)
        if !ledger.confirmed.isEmpty {
            let hash = try ledger.anchor.flatMap { try Self.hash(ofRow: $0.row, in: pages) }
            if hash == nil || hash != ledger.anchor?.sha256 { try change { $0.doubt() } }
        }
        return pages
    }

    private static func openLedger(_ url: URL) throws -> SQLiteFile {
        let file = try SQLiteFile(url, readOnly: false)
        try file.run("CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY CHECK (id = 1), state BLOB NOT NULL)")
        return file
    }

    private static func hash(ofRow row: Int, in pages: SQLiteFile) throws -> Data? {
        var hash: Data?
        try pages.run("SELECT sha256 FROM page WHERE rowid = ?", [.integer(row)]) { hash = $0.blob(0); return false }
        return hash
    }

    // Both read the columns every query here starts with: rowid, device, storage instance, page and hash.

    private static func source(_ row: SQLiteFile.Row) -> PageStore.Source {
        PageStore.Source(deviceID: UInt64(bitPattern: Int64(row.integer(1))), storageInstance: UInt64(bitPattern: Int64(row.integer(2))))
    }

    private static func key(_ row: SQLiteFile.Row) -> PageKey {
        PageKey(
            pendantId: UInt64(bitPattern: Int64(row.integer(1))), storageInstance: UInt64(bitPattern: Int64(row.integer(2))),
            pageIndex: row.integer(3), sha256: row.blob(4).map { String(format: "%02x", $0) }.joined()
        )
    }
}
