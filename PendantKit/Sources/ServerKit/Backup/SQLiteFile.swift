import Foundation
import SQLite3

struct SQLiteError: Error {
    let code: Int32
    let message: String
}

/// One connection to a database file. Not for use from two threads at once.
final class SQLiteFile {
    enum Value {
        case integer(Int)
        case blob(Data)
    }

    struct Row {
        fileprivate let statement: OpaquePointer

        func integer(_ column: Int32) -> Int { Int(sqlite3_column_int64(statement, column)) }

        func blob(_ column: Int32) -> Data {
            guard let bytes = sqlite3_column_blob(statement, column) else { return Data() }
            return Data(bytes: bytes, count: Int(sqlite3_column_bytes(statement, column)))
        }
    }

    private let handle: OpaquePointer

    init(_ url: URL, readOnly: Bool) throws {
        var handle: OpaquePointer?
        let flags = readOnly ? SQLITE_OPEN_READONLY : SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE
        let result = sqlite3_open_v2(url.path, &handle, flags, nil)
        guard result == SQLITE_OK, let handle else {
            sqlite3_close(handle)
            throw SQLiteError(code: result, message: String(cString: sqlite3_errstr(result)))
        }
        sqlite3_busy_timeout(handle, 5000)
        self.handle = handle
    }

    deinit { sqlite3_close(handle) }

    /// - Parameter read: gets each row, and returns false to stop.
    func run(_ sql: String, _ values: [Value] = [], read: (Row) throws -> Bool = { _ in true }) throws {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(handle, sql, -1, &statement, nil) == SQLITE_OK, let statement else { throw lastError() }
        // Also ends the read, which would otherwise keep the write-ahead log from being reused.
        defer { sqlite3_finalize(statement) }
        for (position, value) in zip(Int32(1)..., values) {
            switch value {
            case .integer(let integer): sqlite3_bind_int64(statement, position, Int64(integer))
            case .blob(let data):
                _ = data.withUnsafeBytes {
                    sqlite3_bind_blob(statement, position, $0.baseAddress, Int32($0.count), unsafeBitCast(-1, to: sqlite3_destructor_type.self))
                }
            }
        }
        while true {
            switch sqlite3_step(statement) {
            case SQLITE_ROW: if try !read(Row(statement: statement)) { return }
            case SQLITE_DONE: return
            default: throw lastError()
            }
        }
    }

    private func lastError() -> SQLiteError {
        SQLiteError(code: sqlite3_errcode(handle), message: String(cString: sqlite3_errmsg(handle)))
    }
}
