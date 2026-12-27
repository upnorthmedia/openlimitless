import Foundation
import SQLite3

/// Deleting: what is hidden, what may be put back, and what is erased from this phone.
///
/// Erasing never decides what a pendant frees. The phone's copy is the proof that the pendant may clear
/// its own, so it stays until the pendant's own answer shows that the page is gone from it, or until the
/// pendant hasn't been heard for `longestWaitForPendant` after the page was due. One that comes back
/// later has to deliver the page again before it may clear it.
extension PageStore {
    /// A pendant that hasn't been heard for this long after a recording was due no longer holds up erasing it.
    static let longestWaitForPendant: TimeInterval = 30 * 24 * 60 * 60

    // MARK: - The list

    /// Hides these recordings at once. All of them or none.
    @discardableResult
    public func delete(_ recordings: [Recording], at now: Date = .now) throws -> [Deletion] {
        let deletions = recordings.map { Deletion(source: $0.source, pages: $0.pages, askedAt: now) }
        try inTransaction { for deletion in deletions { try insert(deletion) } }
        return deletions
    }

    /// The time to put a recording back is over.
    public struct TooLate: Error {
        public init() {}
    }

    /// Shows a recording again. It undoes every deletion that hides a part of it, or that part would
    /// stay hidden. Throws `TooLate`, and changes nothing, once the time of one of them is over.
    public func putBack(_ recording: DeletedRecording, at now: Date = .now) throws {
        try inTransaction {
            for deletion in recording.deletions {
                try run("SELECT 1 FROM deletion WHERE id = ? AND undone_at_ms IS NULL AND erase_after_ms <= ?", [.id(deletion.id), .date(now)]) { _ in
                    throw TooLate()
                }
                try run("UPDATE deletion SET undone_at_ms = ? WHERE id = ? AND undone_at_ms IS NULL", [.date(now), .id(deletion.id)])
            }
        }
    }

    /// Ends the time to undo it.
    public func eraseSoon(_ recording: DeletedRecording, at now: Date = .now) throws {
        try inTransaction {
            for deletion in recording.deletions {
                try run(
                    "UPDATE deletion SET erase_after_ms = min(erase_after_ms, ?) WHERE id = ? AND undone_at_ms IS NULL",
                    [.date(now), .id(deletion.id)]
                )
            }
        }
    }

    /// Everything ever deleted, in the order it was asked for.
    public func deletions() throws -> [Deletion] {
        try deletions(where: "true")
    }

    /// What can still be put back and has pages on this phone, last deleted first. What was deleted together
    /// is in the order of the recordings list.
    public func recentlyDeleted(at now: Date = .now) throws -> [DeletedRecording] {
        var found: [DeletedRecording] = []
        for group in Self.grouped(try deletions(where: "undone_at_ms IS NULL AND erase_after_ms > ?", [.date(now)])) {
            let recordings = try recordings(in: group)
            guard !recordings.isEmpty else { continue }
            found.append(DeletedRecording(
                deletions: group.sorted { ($0.askedAt, $0.id.uuidString) < ($1.askedAt, $1.id.uuidString) },
                startedAt: recordings.compactMap(\.startedAt).min(),
                duration: recordings.reduce(0) { $0 + $1.duration },
                hasEncryptedAudio: recordings.contains(where: \.hasEncryptedAudio)
            ))
        }
        func order(_ recording: DeletedRecording) -> (Date, Date) {
            (recording.deletions.last?.askedAt ?? .distantPast, recording.startedAt ?? .distantPast)
        }
        return found.sorted { order($0) > order($1) }
    }

    /// The deletions of each recording: two phones can delete the same one, or parts of it.
    private static func grouped(_ deletions: [Deletion]) -> [[Deletion]] {
        var left = deletions, groups: [[Deletion]] = []
        while let first = left.popLast() {
            var group = [first]
            while let next = left.firstIndex(where: { other in group.contains { $0.overlaps(other) } }) {
                group.append(left.remove(at: next))
            }
            groups.append(group)
        }
        return groups
    }

    /// - Parameter deletions: each overlaps another, so together they have no gap.
    private func recordings(in deletions: [Deletion]) throws -> [Recording] {
        var builder = RecordingBuilder()
        guard let source = deletions.first?.source, let first = deletions.map(\.pages.lowerBound).min(),
              let last = deletions.map(\.pages.upperBound).max() else { return [] }
        try run("""
            SELECT page_index, started_at_ms, packet_count, encrypted_count, ifnull(from_ms, 0), ifnull(to_ms, 0),
                max(packet_count + encrypted_count)
            FROM page LEFT JOIN page_times USING (device_id, storage_instance, page_index, sha256)
            WHERE device_id = ? AND storage_instance = ? AND page_index BETWEEN ? AND ?
                AND (packet_count > 0 OR encrypted_count > 0)
            GROUP BY page_index ORDER BY page_index
            """, .source(source) + [.integer(first), .integer(last)]
        ) {
            builder.add(RecordingBuilder.Page(
                source: source, index: Int(sqlite3_column_int64($0, 0)), startedAt: sqlite3_column_int64($0, 1),
                packets: Int(sqlite3_column_int64($0, 2)), encryptedChunks: Int(sqlite3_column_int64($0, 3)),
                audio: sqlite3_column_int64($0, 4)..<sqlite3_column_int64($0, 5)
            ))
        }
        return builder.finish()
    }

    /// The pages nobody may see.
    public func deletedPages() throws -> DeletedPages {
        DeletedPages(try deletions(where: "undone_at_ms IS NULL"))
    }

    // MARK: - Erasing

    /// Notes what a pendant answered about its storage, to this app's own question. Nothing else tells
    /// the phone that a page is gone from it.
    public func heard(_ storage: PendantStatus.Storage, from source: Source, at now: Date = .now) throws {
        // A pendant that names no pages shows nothing about any of them, but still which storage it has.
        try run(
            "INSERT OR REPLACE INTO pendant_storage (device_id, storage_instance, oldest_page, heard_at_ms) VALUES (?, ?, ?, ?)",
            .source(source) + [.integer(storage.pages?.lowerBound ?? 0), .date(now)]
        )
    }

    /// Pages that are due, and that the pendant shows are gone from it, or that it has had 30 days to
    /// clear without being heard. Takes the time now after what `isDue` takes.
    private static func erasable(_ isDue: String) -> String { """
        SELECT page.rowid FROM deletion
        JOIN page ON page.device_id = deletion.device_id AND page.storage_instance = deletion.storage_instance
            AND page.page_index BETWEEN deletion.first_page AND deletion.last_page
        LEFT JOIN pendant_storage AS pendant ON pendant.device_id = page.device_id
        WHERE \(isDue) AND (
            pendant.storage_instance <> page.storage_instance
            OR pendant.oldest_page > page.page_index
            OR max(deletion.erase_after_ms, ifnull(pendant.heard_at_ms, 0)) + \(Int(longestWaitForPendant * 1000)) <= ?
        )
        """ }

    /// Erases what is due from the page database and its journal, then looks with a connection of its
    /// own. A deletion counts as erased once nothing of it is found there.
    ///
    /// - Parameter cleaned: the deletions whose words, sound and waiting uploads are gone already. One that
    ///   came since is left for the next time, or it would count as erased while those are still there.
    /// - Returns: what was found gone. Whatever was not is tried again next time.
    @discardableResult
    public func eraseDue(_ cleaned: [Deletion], at now: Date = .now) throws -> [Deletion] {
        let ids = Value.text("[" + cleaned.map { "\"\($0.id.uuidString.lowercased())\"" }.joined(separator: ",") + "]")
        let isDue = "deletion.undone_at_ms IS NULL AND deletion.erase_after_ms <= ? AND deletion.id IN (SELECT value FROM json_each(?))"
        try inTransaction {
            // Also when a page arrived after the rest of its recording was erased.
            try run("""
                UPDATE deletion SET erased_at_ms = NULL WHERE erased_at_ms IS NOT NULL AND \(isDue) AND EXISTS (
                    SELECT 1 FROM page WHERE page.device_id = deletion.device_id
                        AND page.storage_instance = deletion.storage_instance
                        AND page.page_index BETWEEN deletion.first_page AND deletion.last_page
                )
                """, [.date(now), ids])
            try run("DELETE FROM page WHERE rowid IN (\(Self.erasable(isDue)))", [.date(now), ids, .date(now)])
        }
        let waiting = try deletions(where: "\(isDue) AND erased_at_ms IS NULL", [.date(now), ids])
        guard !waiting.isEmpty else { return [] }
        let gone = try waiting.filter { try !hasPages(of: $0) }
        guard !gone.isEmpty else { return [] }
        try emptyJournal()
        let checked = try gone.filter(isGoneFromDisk)
        try inTransaction {
            for deletion in checked { try run("UPDATE deletion SET erased_at_ms = ? WHERE id = ?", [.date(now), .id(deletion.id)]) }
        }
        return checked
    }

    /// Recordings that are due and that nobody has found gone from this phone yet.
    ///
    /// - Returns: how many stay because their pendant may still hold them, and how many for another reason,
    ///   such as a file that is in use.
    public func unfinished(at now: Date = .now) throws -> (forPendant: Int, otherwise: Int) {
        let isDue = "deletion.undone_at_ms IS NULL AND deletion.erase_after_ms <= ?"
        var held: Set<String> = []
        try run("""
            SELECT DISTINCT deletion.id FROM deletion
            JOIN page ON page.device_id = deletion.device_id AND page.storage_instance = deletion.storage_instance
                AND page.page_index BETWEEN deletion.first_page AND deletion.last_page
            WHERE \(isDue) AND page.rowid NOT IN (\(Self.erasable(isDue)))
            """, [.date(now), .date(now), .date(now)]) { row in Self.text(row, 0).map { _ = held.insert($0) } }
        let left = try deletions(where: isDue, [.date(now)]).filter { try $0.erasedAt == nil || hasPages(of: $0) }
        let recordings = Self.grouped(left)
        let forPendant = recordings.count { $0.contains { held.contains($0.id.uuidString.lowercased()) } }
        return (forPendant, recordings.count - forPendant)
    }

    private static let pagesOfDeletion = "WHERE device_id = ? AND storage_instance = ? AND page_index BETWEEN ? AND ?"

    private func hasPages(of deletion: Deletion) throws -> Bool {
        var found = false
        try run("SELECT 1 FROM page \(Self.pagesOfDeletion) LIMIT 1", .pages(of: deletion)) { _ in found = true }
        return found
    }

    /// The journal still has the pages as they were saved, until it is folded in and cut to nothing.
    private func emptyJournal() throws {
        guard let url else { return }
        // The backup reads the same file now and then. Waiting for it is not worth more than a moment:
        // what isn't finished now is finished the next time.
        sqlite3_busy_timeout(database, 2000)
        defer { sqlite3_busy_timeout(database, 0) }
        var wasBusy = true
        try run("PRAGMA wal_checkpoint(TRUNCATE)") { wasBusy = sqlite3_column_int($0, 0) != 0 }
        guard !wasBusy else { throw StorageError(message: "the page database is in use") }
        try flushToDisk(url)
    }

    private func isGoneFromDisk(_ deletion: Deletion) throws -> Bool {
        guard let url else { return true }
        var reader: OpaquePointer?
        defer { sqlite3_close(reader) }
        guard sqlite3_open_v2(url.path, &reader, SQLITE_OPEN_READONLY, nil) == SQLITE_OK, let reader else {
            throw lastError(reader)
        }
        var found = false
        for table in ["page", "page_times"] {
            try run("SELECT 1 FROM \(table) \(Self.pagesOfDeletion) LIMIT 1", .pages(of: deletion), on: reader) { _ in found = true }
        }
        return !found
    }

    // MARK: - Agreeing with a server

    /// How far a server's list has been read. Nil when it has to be read from its start.
    public func deletionCursor(of holder: String) throws -> String? {
        var after: String?
        try run("SELECT after FROM deletion_server WHERE holder = ?", [.text(holder)]) { after = Self.text($0, 0) }
        return after
    }

    /// Starts over with another server, or with one that was put back from a backup: it may know nothing
    /// of what this phone has told it, so everything is sent again.
    public func agree(with holder: String) throws {
        var known: String?
        try run("SELECT holder FROM deletion_server") { known = Self.text($0, 0) }
        guard known != holder else { return }
        try inTransaction {
            try run("INSERT OR REPLACE INTO deletion_server (id, holder, after) VALUES (1, ?, NULL)", [.text(holder)])
            try run("UPDATE deletion SET server_status = NULL")
        }
    }

    /// Follows what the server said, all of it or none.
    ///
    /// - Parameter after: where to go on reading its list. Nil when this is the answer to a request.
    public func follow(_ said: [Deletion], upTo after: String? = nil, from holder: String, at now: Date = .now) throws {
        try inTransaction {
            for deletion in said { try follow(deletion, at: now) }
            guard let after else { return }
            try run("UPDATE deletion_server SET after = ? WHERE holder = ?", [.text(after), .text(holder)])
        }
    }

    private func follow(_ said: Deletion, at now: Date) throws {
        guard let known = try deletions(where: "id = ?", [.id(said.id)]).first else {
            let isErasing = [.erasing, .erased].contains(said.serverStatus)
            return try insert(Deletion(
                id: said.id, source: said.source, pages: said.pages, askedAt: said.askedAt,
                eraseAfter: isErasing ? min(said.eraseAfter, now) : said.eraseAfter,
                undoneAt: said.serverStatus == .undone ? said.undoneAt ?? now : nil, serverStatus: said.serverStatus
            ))
        }
        // An id belongs to one deletion. An answer about other pages may not hide or erase them.
        guard known.source == said.source, known.pages == said.pages else {
            throw StorageError(message: "the server gave a deletion other pages")
        }
        try run("UPDATE deletion SET server_status = ? WHERE id = ?", [.text(said.serverStatus?.rawValue), .id(said.id)])
        switch said.serverStatus {
        case .undone:
            try run("UPDATE deletion SET undone_at_ms = ifnull(undone_at_ms, ?) WHERE id = ?", [.date(said.undoneAt ?? now), .id(said.id)])
        case .erasing, .erased:
            // What was put back here before the phone heard of this stays: it may be the only copy.
            try run(
                "UPDATE deletion SET erase_after_ms = min(erase_after_ms, ?) WHERE id = ? AND undone_at_ms IS NULL",
                [.date(min(said.eraseAfter, now)), .id(said.id)]
            )
        case .waiting, nil:
            // A server that isn't told, or doesn't read, what was left of the 30 days counts them from when it
            // heard. They began when somebody deleted it, so the earlier end holds, and at that end this phone
            // tells the server to erase it.
            try run(
                "UPDATE deletion SET erase_after_ms = min(erase_after_ms, ?) WHERE id = ? AND undone_at_ms IS NULL",
                [.date(said.eraseAfter), .id(said.id)]
            )
        }
    }

    /// Notes that the server refused to undo it, because it is erased there or was never known. What was
    /// put back here stays here.
    public func stopUndoing(_ deletion: Deletion, as status: Deletion.ServerStatus) throws {
        try run("UPDATE deletion SET server_status = ? WHERE id = ?", [.text(status.rawValue), .id(deletion.id)])
    }

    // MARK: - Rows

    private func insert(_ deletion: Deletion) throws {
        try run("""
            INSERT INTO deletion (
                device_id, storage_instance, first_page, last_page, id, asked_at_ms, erase_after_ms,
                erased_at_ms, undone_at_ms, server_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, .pages(of: deletion) + [
                .id(deletion.id), .date(deletion.askedAt), .date(deletion.eraseAfter),
                .date(deletion.erasedAt), .date(deletion.undoneAt), .text(deletion.serverStatus?.rawValue),
            ])
    }

    private func deletions(where condition: String, _ values: [Value] = []) throws -> [Deletion] {
        var found: [Deletion] = []
        try run("""
            SELECT id, device_id, storage_instance, first_page, last_page, asked_at_ms, erase_after_ms,
                erased_at_ms, undone_at_ms, server_status
            FROM deletion WHERE \(condition) ORDER BY asked_at_ms, id
            """, values) { row in
            guard let id = Self.text(row, 0).flatMap(UUID.init) else { throw StorageError(message: "a deletion has no id") }
            found.append(Deletion(
                id: id,
                source: Source(
                    deviceID: UInt64(bitPattern: sqlite3_column_int64(row, 1)),
                    storageInstance: UInt64(bitPattern: sqlite3_column_int64(row, 2))
                ),
                pages: Int(sqlite3_column_int64(row, 3))...Int(sqlite3_column_int64(row, 4)),
                askedAt: Self.date(row, 5) ?? .distantPast, eraseAfter: Self.date(row, 6),
                erasedAt: Self.date(row, 7), undoneAt: Self.date(row, 8),
                serverStatus: Self.text(row, 9).flatMap(Deletion.ServerStatus.init)
            ))
        }
        return found
    }

    fileprivate enum Value {
        case integer(Int)
        case bits(UInt64)
        case text(String?)
        case date(Date?)

        static func id(_ id: UUID) -> Value { .text(id.uuidString.lowercased()) }
    }

    private func run(
        _ sql: String, _ values: [Value] = [], on connection: OpaquePointer? = nil, read: (OpaquePointer) throws -> Void = { _ in }
    ) throws {
        let statement = try prepare(sql, on: connection)
        defer { sqlite3_finalize(statement) }
        for (position, value) in zip(Int32(1)..., values) {
            switch value {
            case .integer(let integer): sqlite3_bind_int64(statement, position, Int64(integer))
            case .bits(let bits): sqlite3_bind_int64(statement, position, Int64(bitPattern: bits))
            case .text(let text?): sqlite3_bind_text(statement, position, text, -1, Self.transient)
            case .date(let date?): sqlite3_bind_int64(statement, position, Int64((date.timeIntervalSince1970 * 1000).rounded()))
            case .text(nil), .date(nil): sqlite3_bind_null(statement, position)
            }
        }
        while try step(statement) { try read(statement) }
    }

    private static func text(_ row: OpaquePointer, _ column: Int32) -> String? {
        sqlite3_column_text(row, column).map { String(cString: $0) }
    }

    private static func date(_ row: OpaquePointer, _ column: Int32) -> Date? {
        guard sqlite3_column_type(row, column) != SQLITE_NULL else { return nil }
        return Date(timeIntervalSince1970: Double(sqlite3_column_int64(row, column)) / 1000)
    }

    private func inTransaction(_ body: () throws -> Void) throws {
        try execute("BEGIN IMMEDIATE")
        do {
            try body()
            try execute("COMMIT")
        } catch {
            sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
            throw error
        }
    }
}

private extension [PageStore.Value] {
    static func source(_ source: PageStore.Source) -> Self { [.bits(source.deviceID), .bits(source.storageInstance)] }

    static func pages(of deletion: Deletion) -> Self {
        source(deletion.source) + [.integer(deletion.pages.lowerBound), .integer(deletion.pages.upperBound)]
    }
}
