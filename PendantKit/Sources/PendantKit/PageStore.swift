import CryptoKit
import Foundation
import SQLite3
import Synchronization

public struct StorageError: Error, LocalizedError {
    let message: String
    public var errorDescription: String? { "Could not save recordings: \(message)" }
}

/// Proof that a run of pages is saved on this phone, so a pendant may free its own copies.
/// Only `PageStore` can make one, after checking the pages on disk.
public struct VerifiedPages: Equatable, Sendable {
    public let source: PageStore.Source
    /// Starts at the oldest page on the pendant and has no gaps.
    public let pages: ClosedRange<Int>

    fileprivate init(source: PageStore.Source, pages: ClosedRange<Int>) {
        self.source = source
        self.pages = pages
    }
}

/// Keeps every page exactly as the pendant sent it. Recordings are derived from these
/// pages, so improving the decoder later never needs the pendant again.
public actor PageStore {
    /// Page numbers are only meaningful within one storage instance of one pendant.
    public struct Source: Hashable, Sendable {
        public let deviceID: UInt64
        public let storageInstance: UInt64

        public init(deviceID: UInt64, storageInstance: UInt64) {
            self.deviceID = deviceID
            self.storageInstance = storageInstance
        }
    }

    /// How sure the store is that a saved copy is what the pendant holds for a page.
    private enum Evidence {
        /// The copy arrived while the pendant could still have been writing the page, or
        /// was saved before copies were told apart. It may be incomplete.
        static let none = 0
        /// A finished page that is empty or cannot be decoded. That is what a failed read
        /// or a damaged transfer looks like, so it counts once it has arrived twice.
        static let unreadable = 1
        /// A finished page that decodes.
        static let readable = 2
        static let enough = 2
    }

    /// Why a page the pendant holds has no proven copy here after a download.
    private enum Miss {
        /// Anything that leaves open whether the pendant sent the page. Never counted.
        static let unclear = 0
        /// A later page arrived in the same download.
        static let passedOver = 1
        /// The download ended at the page, and the pendant was still there.
        static let stoppedThere = 2
    }

    /// The newest finished pages stay on the pendant until newer ones exist, so the pages
    /// nearest to where it is writing are sent again later before they are freed.
    static let pagesKeptOnPendant = 8

    /// A pendant has room for 95,232 pages. One that says it holds far more is not believed,
    /// because a row for each would fill the phone.
    private static let mostPagesNoted = 200_000

    /// No page has this number.
    private static let anyPage = -1

    // Used only from this actor, and closed once nothing else can reach it.
    private nonisolated(unsafe) let database: OpaquePointer
    private static let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
    private let url: URL?
    /// What this run of the app noted of each pendant, oldest first: the row of `missed_page` before each
    /// sync's own, and how many arrivals the app knew of then. A skip counts nothing else. Never written
    /// down: a page can come when the drive takes no write, and once the app is closed nothing tells that
    /// from an ordinary close.
    private var noted: [Source: [(after: Int64, arrivals: Int)]] = [:]
    private nonisolated let arrivals = Mutex(Arrivals())

    /// Pages that came outside a download, numbered in the order they came.
    private struct Arrivals {
        var count = 0
        /// The number of each page's last arrival. Nil stands for a pendant that nothing names.
        var last: [Source?: [Int: Int]] = [:]
    }

    /// Pass nil for a temporary in-memory store. It can never vouch for a page.
    public init(url: URL?) throws {
        self.url = url
        if let url {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        }
        var handle: OpaquePointer?
        let result = sqlite3_open_v2(
            url?.path ?? ":memory:", &handle,
            SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_FULLMUTEX, nil
        )
        guard result == SQLITE_OK, let handle else {
            sqlite3_close(handle)
            throw StorageError(message: String(cString: sqlite3_errstr(result)))
        }
        // The primary key includes a content hash because the pendant can send an unfinished
        // copy of a page before the finished one. Both are kept; readers use the fullest.
        // fullfsync keeps commits and checkpoints in order on disk. See `flushToDisk` for
        // why it is not enough before a pendant frees anything.
        let schema = """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = FULL;
            PRAGMA fullfsync = ON;
            CREATE TABLE IF NOT EXISTS page (
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                sha256 BLOB NOT NULL,
                session INTEGER NOT NULL,
                run INTEGER NOT NULL,
                started_at_ms INTEGER NOT NULL,
                packet_count INTEGER NOT NULL,
                encrypted_count INTEGER NOT NULL,
                body BLOB NOT NULL,
                evidence INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (device_id, storage_instance, page_index, sha256)
            );
            CREATE INDEX IF NOT EXISTS page_audio ON page (device_id, storage_instance, page_index)
                WHERE packet_count > 0 OR encrypted_count > 0;
            -- `FlashPage.audio` of each page with audio, noted when the list first needs it. A table of
            -- its own, so noting it never writes to a saved page.
            CREATE TABLE IF NOT EXISTS page_sound (
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                sha256 BLOB NOT NULL,
                from_ms INTEGER NOT NULL,
                to_ms INTEGER NOT NULL,
                PRIMARY KEY (device_id, storage_instance, page_index, sha256)
            ) WITHOUT ROWID;
            -- A row for each download that ended without a proven copy of a page the pendant holds.
            -- `kind` is one of `Miss`, `copies` is what `copies(of:)` gave then, and `id` keeps the order
            -- when the clock does not. No row says a page may be freed.
            CREATE TABLE IF NOT EXISTS missed_page (
                id INTEGER PRIMARY KEY,
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                connection INTEGER NOT NULL,
                missed_at_ms INTEGER NOT NULL,
                kind INTEGER NOT NULL,
                copies INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS missed_page_page ON missed_page (device_id, storage_instance, page_index);
            -- What may have arrived without a trace in `missed_page`: the page it names, or any page of a
            -- download that was not noted, which has `anyPage`.
            CREATE TABLE IF NOT EXISTS unnoted_arrival (
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY (device_id, storage_instance, page_index)
            ) WITHOUT ROWID;
            """
        // Version 1 had no evidence column. Its pages count as unproven until they arrive again.
        let upgrade = """
            BEGIN IMMEDIATE;
            ALTER TABLE page ADD COLUMN evidence INTEGER NOT NULL DEFAULT 0;
            PRAGMA user_version = 2;
            COMMIT;
            """
        var version: OpaquePointer?
        let isVersion1 = sqlite3_prepare_v2(handle, "PRAGMA user_version", -1, &version, nil) == SQLITE_OK
            && sqlite3_step(version) == SQLITE_ROW && sqlite3_column_int(version, 0) == 1
        sqlite3_finalize(version)
        guard sqlite3_exec(handle, schema, nil, nil, nil) == SQLITE_OK,
              sqlite3_exec(handle, isVersion1 ? upgrade : "PRAGMA user_version = 2", nil, nil, nil) == SQLITE_OK else {
            let message = String(cString: sqlite3_errmsg(handle))
            sqlite3_close(handle)
            throw StorageError(message: message)
        }
        database = handle
    }

    deinit {
        sqlite3_close(database)
    }

    /// Saves all of the pages or none of them.
    ///
    /// - Parameter openPage: The page the pendant was writing when it was asked for these.
    ///   Only earlier pages were certainly finished, so only they can later be freed.
    public func save(_ pages: [StoredPage], from source: Source, finishedBefore openPage: Int = .min) throws {
        try execute("BEGIN IMMEDIATE")
        do {
            // Writing the body again repairs a saved copy that no longer matches its hash.
            let statement = try prepare("""
                INSERT INTO page VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (device_id, storage_instance, page_index, sha256)
                DO UPDATE SET body = excluded.body, evidence = evidence + excluded.evidence
                """)
            defer { sqlite3_finalize(statement) }
            for page in pages {
                // An undecodable page is still kept, so a later version can try again.
                let decoded = try? FlashPage(page.body)
                sqlite3_reset(statement)
                bind(source, to: statement)
                sqlite3_bind_int64(statement, 3, Int64(page.index))
                bind(Data(SHA256.hash(data: page.body)), at: 4, to: statement)
                sqlite3_bind_int64(statement, 5, Int64(page.session))
                sqlite3_bind_int64(statement, 6, Int64(page.run))
                sqlite3_bind_int64(statement, 7, decoded?.startedAt ?? 0)
                sqlite3_bind_int64(statement, 8, Int64(decoded?.opusPackets.count ?? 0))
                sqlite3_bind_int64(statement, 9, Int64(decoded?.encryptedChunks ?? 0))
                bind(page.body, at: 10, to: statement)
                let evidence = page.index >= openPage ? Evidence.none
                    : decoded == nil || page.body.isEmpty ? Evidence.unreadable : Evidence.readable
                sqlite3_bind_int64(statement, 11, Int64(evidence))
                guard sqlite3_step(statement) == SQLITE_DONE else { throw lastError() }
            }
            try execute("COMMIT")
        } catch {
            sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
            throw error
        }
    }

    public func savedPageIndexes(from source: Source) throws -> IndexSet {
        let statement = try prepare("SELECT DISTINCT page_index FROM page WHERE device_id = ? AND storage_instance = ?")
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        var indexes = IndexSet()
        while try step(statement) { indexes.insert(Int(sqlite3_column_int64(statement, 0))) }
        return indexes
    }

    /// Pages the pendant does not need to send again before it can free them: those with a proven
    /// copy whose bytes are still what arrived. Reads every such copy in the range.
    public func provenPageIndexes(from source: Source, in range: Range<Int> = 0..<Int.max) throws -> IndexSet {
        let statement = try prepare("""
            SELECT page_index, sha256, body FROM page
            WHERE device_id = ? AND storage_instance = ? AND page_index >= ? AND page_index < ? AND evidence >= ?
            """)
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        sqlite3_bind_int64(statement, 3, Int64(range.lowerBound))
        sqlite3_bind_int64(statement, 4, Int64(range.upperBound))
        sqlite3_bind_int64(statement, 5, Int64(Evidence.enough))
        var indexes = IndexSet()
        while try step(statement) {
            guard data(statement, 1) == Data(SHA256.hash(data: data(statement, 2))) else { continue }
            indexes.insert(Int(sqlite3_column_int64(statement, 0)))
        }
        return indexes
    }

    /// The pages a pendant may free, given what it just reported, or nil if there are none.
    ///
    /// The run starts at the pendant's oldest page and stops before the first page that
    /// lacks a proven copy whose bytes, read back from disk, still match their hash. It
    /// never reaches the page being written or the few before it.
    public func pagesSafeToFree(on info: PendantInfo, holding storage: PendantStatus.Storage) throws -> VerifiedPages? {
        guard let url, let held = storage.pages, held.lowerBound < held.upperBound - Self.pagesKeptOnPendant else { return nil }
        try flushToDisk(url)
        // A second connection holds nothing in memory, so it reads what the app would find
        // on disk if it started again now.
        var reader: OpaquePointer?
        defer { sqlite3_close(reader) }
        guard sqlite3_open_v2(url.path, &reader, SQLITE_OPEN_READONLY, nil) == SQLITE_OK, let reader else {
            throw lastError(reader)
        }
        let source = Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
        let statement = try prepare("""
            SELECT page_index, sha256, body FROM page
            WHERE device_id = ? AND storage_instance = ? AND page_index >= ? AND page_index < ? AND evidence >= ?
            ORDER BY page_index
            """, on: reader)
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        sqlite3_bind_int64(statement, 3, Int64(held.lowerBound))
        sqlite3_bind_int64(statement, 4, Int64(held.upperBound - Self.pagesKeptOnPendant))
        sqlite3_bind_int64(statement, 5, Int64(Evidence.enough))
        var next = held.lowerBound
        while try step(statement) {
            let index = Int(sqlite3_column_int64(statement, 0))
            guard index <= next else { break }
            if index == next, data(statement, 1) == Data(SHA256.hash(data: data(statement, 2))) { next += 1 }
        }
        return next > held.lowerBound ? VerifiedPages(source: source, pages: held.lowerBound...next - 1) : nil
    }

    /// Has to be on the drive before the pendant is asked for pages. If the app ends, or can write
    /// nothing more, before `noteMisses`, a page can have arrived and left no other trace.
    func downloadBegins(from source: Source) throws {
        try leaveMark(for: Self.anyPage, from: source)
    }

    /// Pages came that `noteMisses` was not told of, so no miss before that counts, whether or not they
    /// can be saved. A page that is saved needs no note: `copies(of:)` tells.
    func noteArrival(of pages: IndexSet, from source: Source) throws {
        do {
            for page in pages { try forgetMisses(of: page, from: source) }
        } catch {
            // The next `noteMisses` reads these, also after the app was closed.
            for page in pages { try leaveMark(for: page, from: source) }
        }
    }

    /// A page came that no `DownloadReport` says arrived, so a skip counts none of its misses noted before.
    /// Has to be said before anything is awaited: this store takes its calls in any order, and a skip can
    /// already wait for its turn.
    ///
    /// - Parameter source: Nil when nothing says which pendant sent it. Then it can be any one's.
    nonisolated func pageCame(_ page: Int, from source: Source?) {
        arrivals.withLock {
            $0.count += 1
            $0.last[source, default: [:]][page] = $0.count
        }
    }

    /// See `DownloadReport.arrivals`.
    nonisolated var arrivalCount: Int { arrivals.withLock { $0.count } }

    private func leaveMark(for page: Int, from source: Source) throws {
        let statement = try prepare("""
            INSERT INTO unnoted_arrival VALUES (?, ?, ?, 1)
            ON CONFLICT (device_id, storage_instance, page_index) DO UPDATE SET count = count + 1
            """)
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        sqlite3_bind_int64(statement, 3, Int64(page))
        _ = try step(statement)
    }

    /// Notes every finished page the pendant holds that has no proven copy here after a
    /// download, and returns what the notes add up to, or nil if no miss counts.
    ///
    /// These notes only describe. Nothing about freeing reads them.
    func noteMisses(of download: DownloadReport, from source: Source) throws -> HeldUpAudio? {
        guard download.offered.count <= Self.mostPagesNoted else { return nil }
        let missed = IndexSet(integersIn: download.offered).subtracting(try provenPageIndexes(from: source, in: download.offered))
        let endedAt = Int64(download.endedAt.timeIntervalSince1970 * 1000)
        let notes: [(after: Int64, arrivals: Int)]
        try execute("BEGIN IMMEDIATE")
        do {
            let connection = try download.connection.map(Int64.init) ?? lastConnection(to: source) ?? endedAt
            // A page that arrived starts over, and so does every page when an earlier download was never
            // noted. A pendant that stops at a page leaves thousands unclear in every download, and
            // only the last download's are kept, because they never count.
            let over = try prepare("""
                DELETE FROM missed_page WHERE device_id = ?1 AND storage_instance = ?2
                AND (kind = \(Miss.unclear) OR copies <> \(Self.copies(of: "missed_page.page_index"))
                    OR EXISTS (
                        SELECT 1 FROM unnoted_arrival AS arrival WHERE device_id = ?1 AND storage_instance = ?2
                        AND (arrival.page_index = missed_page.page_index
                            OR arrival.page_index = \(Self.anyPage) AND arrival.count > 1)
                    ))
                """)
            defer { sqlite3_finalize(over) }
            bind(source, to: over)
            _ = try step(over)
            for page in download.lostArrivals { try forgetMisses(of: page, from: source) }
            // SQLite gives the numbers of deleted rows at the end out again.
            let last = try lastMiss()
            notes = (noted[source] ?? []).filter { $0.after < last } + [(last, download.arrivals)]

            let miss = try prepare("INSERT INTO missed_page VALUES (NULL, ?1, ?2, ?3, ?4, ?5, ?6, \(Self.copies(of: "?3")))")
            defer { sqlite3_finalize(miss) }
            for page in missed {
                let hasArrived = download.arrived.contains(page)
                // Saving it can have failed, and then no copy shows that it came.
                if hasArrived { try forgetMisses(of: page, from: source) }
                let kind = if !download.isConclusive || hasArrived { Miss.unclear }
                    else if page < download.arrived.last ?? .min { Miss.passedOver }
                    else if page == download.stoppedAt { Miss.stoppedThere }
                    else { Miss.unclear }
                sqlite3_reset(miss)
                bind(source, to: miss)
                sqlite3_bind_int64(miss, 3, Int64(page))
                sqlite3_bind_int64(miss, 4, connection)
                sqlite3_bind_int64(miss, 5, endedAt)
                sqlite3_bind_int64(miss, 6, Int64(kind))
                _ = try step(miss)
            }
            let noted = try prepare("DELETE FROM unnoted_arrival WHERE device_id = ? AND storage_instance = ?")
            defer { sqlite3_finalize(noted) }
            bind(source, to: noted)
            _ = try step(noted)
            try execute("COMMIT")
        } catch {
            sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
            throw error
        }
        noted[source] = notes
        return try heldUpAudio(in: missed.subtracting(download.arrived), of: source)
    }

    /// What the notes add up to once more pages have arrived than `noteMisses` was told of.
    func heldUpAudio(offered: Range<Int>, arrived: IndexSet, from source: Source) throws -> HeldUpAudio? {
        let missed = IndexSet(integersIn: offered).subtracting(try provenPageIndexes(from: source, in: offered))
        return try heldUpAudio(in: missed.subtracting(arrived), of: source)
    }

    /// What a skip may go by: `heldUpAudio`, with only the misses that no page can have ended unnoticed.
    /// They start over whenever the app does, so they can be fewer than the notice says. None count while
    /// a download runs.
    func heldUpAudioForSkip(offered: Range<Int>, from source: Source) throws -> HeldUpAudio? {
        guard let notes = noted[source], let first = notes.first else { return nil }
        let missed = IndexSet(integersIn: offered).subtracting(try provenPageIndexes(from: source, in: offered))
        let came = arrivals.withLock { arrivals in
            (arrivals.last[source] ?? [:]).merging(arrivals.last[nil as Source?] ?? [:], uniquingKeysWith: max)
        }
        // A page that came counts from the first notes made after that.
        let late = came.filter { missed.contains($0.key) }.map { page, arrival in
            " WHEN \(page) THEN \(notes.first { $0.arrivals >= arrival }?.after ?? .max)"
        }
        let after = late.isEmpty ? "\(first.after)" : "CASE page_index\(late.joined()) ELSE \(first.after) END"
        return try heldUpAudio(in: missed, of: source, where: """
            id > \(after) AND NOT EXISTS (
                SELECT 1 FROM unnoted_arrival WHERE device_id = ?1 AND storage_instance = ?2 AND page_index = \(Self.anyPage)
            )
            """)
    }

    private func lastMiss() throws -> Int64 {
        let statement = try prepare("SELECT coalesce(max(id), 0) FROM missed_page")
        defer { sqlite3_finalize(statement) }
        return try step(statement) ? sqlite3_column_int64(statement, 0) : 0
    }

    private func forgetMisses(of page: Int, from source: Source) throws {
        let statement = try prepare("DELETE FROM missed_page WHERE device_id = ? AND storage_instance = ? AND page_index = ?")
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        sqlite3_bind_int64(statement, 3, Int64(page))
        _ = try step(statement)
    }

    /// A number that grows whenever a finished page arrives, whether or not that proves it. A miss
    /// noted under a smaller one was before an arrival, even if it could not be deleted then.
    private static func copies(of page: String) -> String {
        "(SELECT coalesce(sum(evidence + 1), 0) FROM page WHERE device_id = ?1 AND storage_instance = ?2 AND page_index = \(page))"
    }

    private func heldUpAudio(in missed: IndexSet, of source: Source, where counts: String = "TRUE") throws -> HeldUpAudio? {
        let statement = try prepare("""
            SELECT page, syncs, connections, first.missed_at_ms, latest.missed_at_ms, latest.kind FROM (
                SELECT page_index AS page, count(*) AS syncs, count(DISTINCT connection) AS connections,
                    min(id) AS first_id, max(id) AS latest_id
                FROM missed_page WHERE device_id = ?1 AND storage_instance = ?2 AND kind <> \(Miss.unclear) AND \(counts)
                GROUP BY page_index
            ) JOIN missed_page AS first ON first.id = first_id JOIN missed_page AS latest ON latest.id = latest_id
            ORDER BY page
            """)
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        var oldest: (page: Int, syncs: Int, connections: Int, first: Date, latest: Date, shape: HeldUpAudio.Shape)?
        var pages = 0
        while try step(statement) {
            let page = Int(sqlite3_column_int64(statement, 0))
            guard missed.contains(page) else { continue }
            pages += 1
            guard oldest == nil else { continue }
            func date(_ column: Int32) -> Date {
                Date(timeIntervalSince1970: Double(sqlite3_column_int64(statement, column)) / 1000)
            }
            oldest = (
                page, Int(sqlite3_column_int64(statement, 1)), Int(sqlite3_column_int64(statement, 2)), date(3), date(4),
                Int(sqlite3_column_int64(statement, 5)) == Miss.passedOver ? .passedOver : .stoppedThere
            )
        }
        return oldest.map {
            HeldUpAudio(
                oldestPage: $0.page, pages: pages, shape: $0.shape, syncs: $0.syncs, connections: $0.connections,
                firstMissedAt: $0.first, lastMissedAt: $0.latest, isEverythingElseSaved: pages == missed.count
            )
        }
    }

    /// The connection of the last download that missed something.
    private func lastConnection(to source: Source) throws -> Int64? {
        let statement = try prepare("""
            SELECT connection FROM missed_page WHERE device_id = ? AND storage_instance = ? ORDER BY id DESC LIMIT 1
            """)
        defer { sqlite3_finalize(statement) }
        bind(source, to: statement)
        return try step(statement) ? sqlite3_column_int64(statement, 0) : nil
    }

    /// All recordings, newest first.
    public func recordings() throws -> [Recording] {
        let statement = try prepare("""
            SELECT device_id, storage_instance, page_index, started_at_ms, packet_count, encrypted_count,
                from_ms, to_ms, page.rowid, max(packet_count + encrypted_count)
            FROM page LEFT JOIN page_sound USING (device_id, storage_instance, page_index, sha256)
            WHERE packet_count > 0 OR encrypted_count > 0
            GROUP BY device_id, storage_instance, page_index
            ORDER BY device_id, storage_instance, page_index
            """)
        defer { sqlite3_finalize(statement) }
        let body = try prepare("SELECT body FROM page WHERE rowid = ?")
        defer { sqlite3_finalize(body) }
        var builder = RecordingBuilder()
        var unnoted: [(row: Int64, audio: Range<Int64>)] = []
        while try step(statement) {
            var audio: Range<Int64> = 0..<0
            if sqlite3_column_type(statement, 6) != SQLITE_NULL {
                audio = sqlite3_column_int64(statement, 6)..<sqlite3_column_int64(statement, 7)
            } else {
                let row = sqlite3_column_int64(statement, 8)
                sqlite3_reset(body)
                sqlite3_bind_int64(body, 1, row)
                // A copy damaged since it was saved counts from the page's start, and is read again
                // next time in case it has been repaired.
                if try step(body), let page = try? FlashPage(data(body, 0)) {
                    audio = page.audio
                    unnoted.append((row, audio))
                }
            }
            builder.add(RecordingBuilder.Page(
                source: Source(
                    deviceID: UInt64(bitPattern: sqlite3_column_int64(statement, 0)),
                    storageInstance: UInt64(bitPattern: sqlite3_column_int64(statement, 1))
                ),
                index: Int(sqlite3_column_int64(statement, 2)),
                startedAt: sqlite3_column_int64(statement, 3),
                packets: Int(sqlite3_column_int64(statement, 4)),
                encryptedChunks: Int(sqlite3_column_int64(statement, 5)),
                audio: audio
            ))
        }
        // The notes only save reading the pages again. A full phone still has to show its recordings.
        try? note(unnoted)
        return builder.finish()
    }

    private func note(_ sounds: [(row: Int64, audio: Range<Int64>)]) throws {
        guard !sounds.isEmpty else { return }
        try execute("BEGIN IMMEDIATE")
        do {
            let statement = try prepare("""
                INSERT OR REPLACE INTO page_sound
                SELECT device_id, storage_instance, page_index, sha256, ?, ? FROM page WHERE rowid = ?
                """)
            defer { sqlite3_finalize(statement) }
            for (row, audio) in sounds {
                sqlite3_reset(statement)
                sqlite3_bind_int64(statement, 1, audio.lowerBound)
                sqlite3_bind_int64(statement, 2, audio.upperBound)
                sqlite3_bind_int64(statement, 3, row)
                _ = try step(statement)
            }
            try execute("COMMIT")
        } catch {
            sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
            throw error
        }
    }

    public func opusPackets(in recording: Recording) throws -> [Data] {
        let statement = try prepare("""
            SELECT body, max(packet_count + encrypted_count) FROM page
            WHERE device_id = ? AND storage_instance = ? AND page_index BETWEEN ? AND ? AND packet_count > 0
            GROUP BY page_index ORDER BY page_index
            """)
        defer { sqlite3_finalize(statement) }
        bind(recording.source, to: statement)
        sqlite3_bind_int64(statement, 3, Int64(recording.pages.lowerBound))
        sqlite3_bind_int64(statement, 4, Int64(recording.pages.upperBound))
        var packets: [Data] = []
        while try step(statement) {
            let count = Int(sqlite3_column_bytes(statement, 0))
            guard count > 0, let bytes = sqlite3_column_blob(statement, 0) else { continue }
            packets += try FlashPage(Data(bytes: bytes, count: count)).opusPackets
        }
        return packets
    }

    /// Makes every commit so far survive a power cut.
    ///
    /// SQLite syncs each commit, but Apple's build stops at F_BARRIERFSYNC even with
    /// `fullfsync` on: writes reach the drive in order and may then sit in its cache.
    /// F_FULLFSYNC makes the drive write its whole cache out. Commits live in the
    /// write-ahead log until SQLite has synced them into the main file, so flushing the log
    /// and then the folder covers both. The main file is left alone because closing a
    /// second descriptor for it would drop SQLite's locks.
    private func flushToDisk(_ url: URL) throws {
        let log = url.path + "-wal"
        for path in [log, url.deletingLastPathComponent().path] {
            let descriptor = open(path, O_RDONLY)
            // The log is missing when nothing was written since it was last folded in.
            if descriptor < 0, errno == ENOENT, path == log { continue }
            guard descriptor >= 0 else { throw StorageError(message: String(cString: strerror(errno))) }
            defer { close(descriptor) }
            guard fcntl(descriptor, F_FULLFSYNC) == 0 else { throw StorageError(message: String(cString: strerror(errno))) }
        }
    }

    // MARK: - SQLite

    private func execute(_ sql: String) throws {
        guard sqlite3_exec(database, sql, nil, nil, nil) == SQLITE_OK else { throw lastError() }
    }

    private func prepare(_ sql: String, on connection: OpaquePointer? = nil) throws -> OpaquePointer {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(connection ?? database, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw lastError(connection)
        }
        return statement
    }

    private func step(_ statement: OpaquePointer) throws -> Bool {
        switch sqlite3_step(statement) {
        case SQLITE_ROW: true
        case SQLITE_DONE: false
        default: throw lastError(sqlite3_db_handle(statement))
        }
    }

    private func data(_ statement: OpaquePointer, _ column: Int32) -> Data {
        guard let bytes = sqlite3_column_blob(statement, column) else { return Data() }
        return Data(bytes: bytes, count: Int(sqlite3_column_bytes(statement, column)))
    }

    private func bind(_ source: Source, to statement: OpaquePointer) {
        sqlite3_bind_int64(statement, 1, Int64(bitPattern: source.deviceID))
        sqlite3_bind_int64(statement, 2, Int64(bitPattern: source.storageInstance))
    }

    private func bind(_ data: Data, at position: Int32, to statement: OpaquePointer) {
        // A nil pointer would bind NULL, so empty data needs its own call.
        if data.isEmpty {
            sqlite3_bind_zeroblob(statement, position, 0)
        } else {
            _ = data.withUnsafeBytes {
                sqlite3_bind_blob(statement, position, $0.baseAddress, Int32($0.count), Self.transient)
            }
        }
    }

    private func lastError(_ connection: OpaquePointer? = nil) -> StorageError {
        StorageError(message: String(cString: sqlite3_errmsg(connection ?? database)))
    }
}
