import Foundation
import SQLite3

/// The page database's tables, and how a database from an older version of the app gets them.
enum PageSchema {
    static let version: Int32 = 3

    /// Opens the way for this version's queries, or throws without having changed the file.
    static func prepare(_ database: OpaquePointer) throws {
        // First, because an app that went on would stamp its own version on a file it does not
        // understand, and show again what a newer one had hidden.
        let found = try integer("PRAGMA user_version", on: database)
        guard found <= version else { throw StorageError.newerApp }
        // fullfsync keeps commits and checkpoints in order on disk. See `PageStore.flushToDisk` for
        // why it is not enough before a pendant frees anything. secure_delete overwrites what is erased.
        try run("PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA fullfsync = ON; PRAGMA secure_delete = ON", on: database)
        guard found < version else { return }
        try run("BEGIN IMMEDIATE", on: database)
        do {
            try upgrade(database)
            try run("PRAGMA user_version = \(version); COMMIT", on: database)
        } catch {
            sqlite3_exec(database, "ROLLBACK", nil, nil, nil)
            throw error
        }
    }

    /// Looks at what is there and not at the version: older apps made their tables one by one, and
    /// could be stopped in between.
    private static func upgrade(_ database: OpaquePointer) throws {
        if try has("table", named: "page_sound", in: database) {
            try run("ALTER TABLE page_sound RENAME TO page_times", on: database)
        }
        // The primary key includes a content hash because the pendant can send an unfinished
        // copy of a page before the finished one. Both are kept; readers use the fullest.
        try run("""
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
            CREATE TABLE IF NOT EXISTS page_times (
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                sha256 BLOB NOT NULL,
                from_ms INTEGER NOT NULL,
                to_ms INTEGER NOT NULL,
                PRIMARY KEY (device_id, storage_instance, page_index, sha256)
            ) WITHOUT ROWID;
            -- A row for each download that ended without a proven copy of a page the pendant holds.
            -- `kind` is one of `PageStore.Miss`, `copies` is what `copies(of:)` gave then, and `id` keeps
            -- the order when the clock does not. No row says a page may be freed.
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
            -- download that was not noted, which has `PageStore.anyPage`.
            CREATE TABLE IF NOT EXISTS unnoted_arrival (
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                page_index INTEGER NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY (device_id, storage_instance, page_index)
            ) WITHOUT ROWID;
            """, on: database)
        // Version 1 had no evidence column. Its pages count as unproven until they arrive again.
        if try integer("SELECT count(*) FROM pragma_table_info('page') WHERE name = 'evidence'", on: database) == 0 {
            try run("ALTER TABLE page ADD COLUMN evidence INTEGER NOT NULL DEFAULT 0", on: database)
        }
        try run("""
            -- What someone deleted. A row stays after its pages are erased, so that a copy which arrives
            -- later stays hidden and is erased too. It holds page numbers and times, and no words.
            CREATE TABLE IF NOT EXISTS deletion (
                id TEXT PRIMARY KEY,
                device_id INTEGER NOT NULL,
                storage_instance INTEGER NOT NULL,
                first_page INTEGER NOT NULL,
                last_page INTEGER NOT NULL CHECK (last_page >= first_page),
                scope TEXT NOT NULL DEFAULT 'all',
                reason TEXT NOT NULL DEFAULT 'person',
                asked_at_ms INTEGER NOT NULL,
                erase_after_ms INTEGER NOT NULL,
                erase_now INTEGER NOT NULL DEFAULT 0,
                erased_at_ms INTEGER,
                undone_at_ms INTEGER,
                server_status TEXT
            );
            -- The name is what keeps version 2 of the app out. It makes a table called page_sound unless
            -- there is one, before it stamps its version, and SQLite refuses that beside this index.
            CREATE INDEX IF NOT EXISTS page_sound ON deletion (device_id, storage_instance, first_page);
            -- The server whose answers `server_status` holds, and how far its list has been read.
            CREATE TABLE IF NOT EXISTS deletion_server (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                holder TEXT NOT NULL,
                after TEXT
            );
            -- What each pendant last answered about its storage.
            CREATE TABLE IF NOT EXISTS pendant_storage (
                device_id INTEGER PRIMARY KEY,
                storage_instance INTEGER NOT NULL,
                oldest_page INTEGER NOT NULL,
                heard_at_ms INTEGER NOT NULL
            );
            -- The backup knows pages by their row. `last` keeps the number of an erased page from being
            -- given to a new one, and `changes` tells the backup to look again at what is there.
            CREATE TABLE IF NOT EXISTS page_row (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last INTEGER NOT NULL,
                changes INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO page_row VALUES (1, 0, 0);
            CREATE TRIGGER IF NOT EXISTS page_erased AFTER DELETE ON page BEGIN
                UPDATE page_row SET last = max(last, old.rowid), changes = changes + 1;
                DELETE FROM page_times WHERE device_id = old.device_id AND storage_instance = old.storage_instance
                    AND page_index = old.page_index AND sha256 = old.sha256;
            END;
            CREATE TRIGGER IF NOT EXISTS deletion_added AFTER INSERT ON deletion BEGIN
                UPDATE page_row SET changes = changes + 1;
            END;
            CREATE TRIGGER IF NOT EXISTS deletion_undone AFTER UPDATE OF undone_at_ms ON deletion BEGIN
                UPDATE page_row SET changes = changes + 1;
            END;
            -- Every saved page that nobody deleted, for whoever shows or uploads pages.
            CREATE VIEW IF NOT EXISTS shown_page AS
                SELECT rowid AS row, * FROM page WHERE NOT EXISTS (
                    SELECT 1 FROM deletion WHERE deletion.undone_at_ms IS NULL
                        AND deletion.device_id = page.device_id AND deletion.storage_instance = page.storage_instance
                        AND page.page_index BETWEEN deletion.first_page AND deletion.last_page
                );
            """, on: database)
    }

    private static func has(_ type: String, named name: String, in database: OpaquePointer) throws -> Bool {
        try integer("SELECT count(*) FROM sqlite_schema WHERE type = '\(type)' AND name = '\(name)'", on: database) > 0
    }

    private static func run(_ sql: String, on database: OpaquePointer) throws {
        guard sqlite3_exec(database, sql, nil, nil, nil) == SQLITE_OK else { throw error(database) }
    }

    private static func integer(_ sql: String, on database: OpaquePointer) throws -> Int32 {
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK, sqlite3_step(statement) == SQLITE_ROW else {
            throw error(database)
        }
        return sqlite3_column_int(statement, 0)
    }

    private static func error(_ database: OpaquePointer) -> StorageError {
        StorageError(message: String(cString: sqlite3_errmsg(database)))
    }
}
