import Foundation

/// What a server has confirmed of the pages saved on this phone. Pages go by their row in the page
/// database: rows are numbered in the order they were saved, and no number is ever given to another page.
struct BackupLedger: Codable, Equatable {
    /// Whose answers these are. A server that was restored may have lost pages it had confirmed.
    struct Holder: Codable, Equatable {
        let serverId: String
        let ownerId: String
        let restoreId: String
    }

    /// The last confirmed row and its hash, to notice when the page database isn't the one the
    /// rows were counted in, such as after the phone was restored from an older backup.
    struct Anchor: Codable, Equatable {
        let row: Int
        let sha256: Data
    }

    /// A page is sent this often before it counts as refused.
    private static let tries = 2

    private(set) var holder: Holder?
    /// Rows whose exact bytes the server has said it holds.
    private(set) var confirmed = IndexSet()
    /// Rows that were confirmed until something changed, or that two answers disagree about. The server
    /// is asked about them first, and only that settles them.
    private(set) var doubted = IndexSet()
    /// Rows of a recording that someone deleted, as the server last said. Nil when a version of the app
    /// that did not know of deleting wrote this.
    private var deletedRows: IndexSet?
    /// How often the server has refused a row that it never confirmed.
    private var refusals: [Int: Int] = [:]
    /// When the server last confirmed a row.
    private(set) var confirmedAt: Date?
    var anchor: Anchor?

    /// Rows the server refused after a second try. They don't hold up the rows after them.
    var refused: IndexSet { IndexSet(refusals.filter { $0.value >= Self.tries }.keys) }

    /// The server does not want these, so it is asked about them and they are not sent.
    var deleted: IndexSet { deletedRows ?? [] }

    /// Nothing confirmed for another holder counts for this one.
    mutating func adopt(_ holder: Holder) {
        guard holder != self.holder else { return }
        self.holder = holder
        doubt()
    }

    mutating func doubt() {
        doubted.formUnion(confirmed.union(deleted))
        confirmed = []
        deletedRows = nil
        refusals = [:]
        confirmedAt = nil
        anchor = nil
    }

    mutating func confirm(_ rows: IndexSet, at time: Date) {
        let rows = undisputed(rows, by: deleted)
        deletedRows?.subtract(doubted)
        guard !rows.isEmpty else { return }
        // What made the server refuse this page may be over for the others too.
        refusals = refused.isDisjoint(with: rows) ? refusals.filter { !rows.contains($0.key) } : [:]
        confirmed.formUnion(rows)
        confirmedAt = time
    }

    /// Forgets what was said of these. Unless the server holds them, they are sent like new ones.
    mutating func stopDoubting(_ rows: IndexSet) {
        doubted.subtract(rows)
        deletedRows?.subtract(rows)
    }

    mutating func setAside(_ rows: IndexSet) {
        let rows = undisputed(rows, by: confirmed)
        confirmed.subtract(doubted)
        deletedRows = deleted.union(rows)
        for row in rows { refusals[row] = nil }
    }

    /// Forgets every other row.
    mutating func keep(only rows: IndexSet) {
        confirmed.formIntersection(rows)
        doubted.formIntersection(rows)
        deletedRows?.formIntersection(rows)
        refusals = refusals.filter { rows.contains($0.key) }
    }

    /// iOS can hand over an answer long after the server gave it, so when two disagree, nothing says
    /// which is the newer one.
    private mutating func undisputed(_ rows: IndexSet, by others: IndexSet) -> IndexSet {
        doubted.formUnion(rows.intersection(others))
        return rows.subtracting(doubted)
    }

    mutating func refuse(_ rows: IndexSet) {
        // A late answer can refuse a row that was sent again and confirmed since.
        for row in rows where !confirmed.contains(row) { refusals[row, default: 0] += 1 }
    }
}
