import CryptoKit
import Foundation
import SQLite3

public struct StorageError: Error, LocalizedError {
    let message: String
    public var errorDescription: String? { "Could not save recordings: \(message)" }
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

    // Used only from this actor, and closed once nothing else can reach it.
    private nonisolated(unsafe) let database: OpaquePointer
    private static let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

    /// Pass nil for a temporary in-memory store.
    public init(url: URL?) throws {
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
        let schema = """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = FULL;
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
                PRIMARY KEY (device_id, storage_instance, page_index, sha256)
            );
            CREATE INDEX IF NOT EXISTS page_audio ON page (device_id, storage_instance, page_index)
                WHERE packet_count > 0 OR encrypted_count > 0;
            PRAGMA user_version = 1;
            """
        guard sqlite3_exec(handle, schema, nil, nil, nil) == SQLITE_OK else {
            let message = String(cString: sqlite3_errmsg(handle))
            sqlite3_close(handle)
            throw StorageError(message: message)
        }
        database = handle
    }

    deinit {
        sqlite3_close(database)
    }

    /// Saves all of the pages or none of them. Saving a page twice has no effect.
    public func save(_ pages: [StoredPage], from source: Source) throws {
        try execute("BEGIN IMMEDIATE")
        do {
            let statement = try prepare("INSERT OR IGNORE INTO page VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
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

    /// All recordings, newest first.
    public func recordings() throws -> [Recording] {
        let statement = try prepare("""
            SELECT device_id, storage_instance, page_index, started_at_ms, packet_count, encrypted_count,
                max(packet_count + encrypted_count)
            FROM page WHERE packet_count > 0 OR encrypted_count > 0
            GROUP BY device_id, storage_instance, page_index
            ORDER BY device_id, storage_instance, page_index
            """)
        defer { sqlite3_finalize(statement) }
        var builder = RecordingBuilder()
        while try step(statement) {
            builder.add(RecordingBuilder.Page(
                source: Source(
                    deviceID: UInt64(bitPattern: sqlite3_column_int64(statement, 0)),
                    storageInstance: UInt64(bitPattern: sqlite3_column_int64(statement, 1))
                ),
                index: Int(sqlite3_column_int64(statement, 2)),
                startedAt: sqlite3_column_int64(statement, 3),
                packets: Int(sqlite3_column_int64(statement, 4)),
                encryptedChunks: Int(sqlite3_column_int64(statement, 5))
            ))
        }
        return builder.finish()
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

    // MARK: - SQLite

    private func execute(_ sql: String) throws {
        guard sqlite3_exec(database, sql, nil, nil, nil) == SQLITE_OK else { throw lastError() }
    }

    private func prepare(_ sql: String) throws -> OpaquePointer {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK, let statement else {
            throw lastError()
        }
        return statement
    }

    private func step(_ statement: OpaquePointer) throws -> Bool {
        switch sqlite3_step(statement) {
        case SQLITE_ROW: true
        case SQLITE_DONE: false
        default: throw lastError()
        }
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

    private func lastError() -> StorageError {
        StorageError(message: String(cString: sqlite3_errmsg(database)))
    }
}
