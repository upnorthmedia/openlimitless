import Foundation

/// How older versions of the app opened the page database, statement for statement, and the files they left.
enum OlderVersion {
    /// Version 2 ran this on every start and then stamped the version, whatever it had been.
    static let version2Opens = """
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
        CREATE TABLE IF NOT EXISTS page_sound (
            device_id INTEGER NOT NULL,
            storage_instance INTEGER NOT NULL,
            page_index INTEGER NOT NULL,
            sha256 BLOB NOT NULL,
            from_ms INTEGER NOT NULL,
            to_ms INTEGER NOT NULL,
            PRIMARY KEY (device_id, storage_instance, page_index, sha256)
        ) WITHOUT ROWID;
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
        CREATE TABLE IF NOT EXISTS unnoted_arrival (
            device_id INTEGER NOT NULL,
            storage_instance INTEGER NOT NULL,
            page_index INTEGER NOT NULL,
            count INTEGER NOT NULL,
            PRIMARY KEY (device_id, storage_instance, page_index)
        ) WITHOUT ROWID;
        """
    static let version2Stamps = "PRAGMA user_version = 2"

    /// Puts saved pages into a file as version 2 made it, with the same rows and what it had noted.
    static func version2(_ url: URL, savedBy newer: URL) -> Database {
        let database = Database(url)
        database.execute(version2Opens)
        database.execute("""
            ATTACH '\(newer.path)' AS newer;
            INSERT INTO page (
                rowid, device_id, storage_instance, page_index, sha256, session, run, started_at_ms, packet_count,
                encrypted_count, body, evidence
            ) SELECT
                rowid, device_id, storage_instance, page_index, sha256, session, run, started_at_ms, packet_count,
                encrypted_count, body, evidence
            FROM newer.page;
            INSERT INTO page_sound SELECT * FROM newer.page_times;
            INSERT INTO missed_page SELECT * FROM newer.missed_page;
            INSERT INTO unnoted_arrival SELECT * FROM newer.unnoted_arrival;
            DETACH newer;
            """)
        database.execute(version2Stamps)
        return database
    }

    /// The first version could not tell a finished copy from an early one, and noted neither times nor misses.
    static func version1(_ url: URL, savedBy newer: URL) -> Database {
        let database = version2(url, savedBy: newer)
        database.execute("DROP TABLE page_sound; DROP TABLE missed_page; DROP TABLE unnoted_arrival; ALTER TABLE page DROP COLUMN evidence; PRAGMA user_version = 1")
        return database
    }
}
