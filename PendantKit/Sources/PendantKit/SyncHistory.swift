import Foundation
import Synchronization
import os

/// What made a sync start.
public enum SyncTrigger: String, Codable, Sendable {
    /// The link to the pendant came up.
    case connected
    /// The link came up after iOS started the app again and handed its pendant back.
    case restored
    /// The person opened the app.
    case opened
    /// The person tapped Sync now.
    case manual
    /// The pendant reported its status without being asked.
    case pendantUpdate
}

/// One sync, as it is kept for the Sync history screen.
public struct SyncRecord: Codable, Equatable, Identifiable, Sendable {
    public enum Ending: Codable, Equatable, Sendable {
        case finished(missingPages: Int)
        case failed(String)
        /// The person disconnected the pendant.
        case stopped
        /// The app stopped running before the sync ended.
        case interrupted
    }

    public let id: UUID
    public let startedAt: Date
    public let trigger: SyncTrigger
    /// True if nobody could see the app when the sync started.
    public let inBackground: Bool
    /// Pages saved for the first time.
    public var pagesCopied = 0
    /// How far the pendant's oldest page moved during the sync, by its own reports.
    public var pagesFreed = 0
    public var endedAt: Date?
    /// Nil while the sync runs.
    public var ending: Ending?
    /// What the pendant kept leaving out, once this sync had finished.
    public var heldUp: HeldUpAudio?
}

/// The syncs this app has run, newest first, kept in a file so they outlive the app.
///
/// Every change is written at once: iOS can end a backgrounded app at any moment, and
/// what a sync had done by then is what the history is for.
public final class SyncHistory: Sendable {
    /// The whole list after each change, for a single consumer.
    public let changes: AsyncStream<[SyncRecord]>

    private static let limit = 500
    private static let log = Logger(subsystem: "PendantKit", category: "history")

    private let url: URL?
    private let list: Mutex<[SyncRecord]>
    private let continuation: AsyncStream<[SyncRecord]>.Continuation

    /// - Parameter url: Where the list is kept. Nil keeps it in memory only.
    public init(url: URL?) {
        self.url = url
        (changes, continuation) = AsyncStream.makeStream(bufferingPolicy: .bufferingNewest(1))
        // A list that cannot be read starts over: it is a log, and no sync depends on it.
        var records = url.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode([SyncRecord].self, from: $0) } ?? []
        // Only a running app ends a sync, so one left open belongs to an app that is gone.
        let open = records.indices.filter { records[$0].ending == nil }
        for index in open { records[index].ending = .interrupted }
        list = Mutex(records)
        if !open.isEmpty { write(records) }
    }

    public var records: [SyncRecord] { list.withLock { $0 } }

    func add(_ record: SyncRecord) {
        change { $0.insert(record, at: 0) }
    }

    /// Does nothing if the record has been dropped to keep the list short.
    func update(_ id: UUID, _ change: (inout SyncRecord) -> Void) {
        self.change { records in
            guard let index = records.firstIndex(where: { $0.id == id }) else { return }
            change(&records[index])
        }
    }

    private func change(_ body: (inout [SyncRecord]) -> Void) {
        let records = list.withLock { records in
            body(&records)
            if records.count > Self.limit { records.removeLast(records.count - Self.limit) }
            // Written under the lock, so the file never ends up older than the list.
            write(records)
            return records
        }
        continuation.yield(records)
    }

    private func write(_ records: [SyncRecord]) {
        guard let url else { return }
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(records).write(to: url, options: .atomic)
        } catch {
            Self.log.error("Could not save the sync history: \(error.localizedDescription, privacy: .public)")
        }
    }
}
