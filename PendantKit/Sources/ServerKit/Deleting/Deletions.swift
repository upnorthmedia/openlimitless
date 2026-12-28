import Foundation
import Observation
import os
import PendantKit

/// Deletes recordings from this phone and tells the server, with or without one.
///
/// A recording is hidden once that is written down. Everything else follows when it can: the server
/// when it answers, the pages when the pendant shows that it no longer needs them.
@MainActor @Observable
public final class Deletions {
    /// What can still be put back, last deleted first.
    public private(set) var recentlyDeleted: [DeletedRecording] = []
    /// Recordings nobody can put back whose pages stay until the pendant has cleared its own.
    public private(set) var waitingForPendant = 0
    /// Recordings nobody can put back that something else keeps from being erased, such as a file in use.
    public private(set) var notErasedYet = 0
    /// Whether the server still has to hear of something. False without a server.
    public private(set) var isWaitingForServer = false
    /// The server is older than deleting, so it keeps what is deleted here.
    public private(set) var serverIsTooOld = false
    /// What nobody may see, also in an answer the server gave before it heard.
    public private(set) var hidden = DeletedPages()

    /// Runs when recordings were hidden or have come back.
    @ObservationIgnored public var listChanged: @MainActor () async -> Void = {}

    @ObservationIgnored private var tidying: Task<Void, Never>?
    /// Everything ever deleted, as last read.
    @ObservationIgnored private var all: [Deletion] = []

    private let store: PageStore
    private let server: ServerConnection
    private let backup: Backup?
    private let cache: TranscriptCache
    private let copies: TemporaryCopies
    private let now: @Sendable () -> Date
    private static let log = Logger(subsystem: "ServerKit", category: "deleting")

    /// - Parameter backup: the only way to the server. Without one, nobody else hears of what is deleted here.
    public init(
        store: PageStore, server: ServerConnection, backup: Backup?, cache: TranscriptCache,
        copies: TemporaryCopies = .app, now: @escaping @Sendable () -> Date = { .now }
    ) {
        self.store = store
        self.server = server
        self.backup = backup
        self.cache = cache
        self.copies = copies
        self.now = now
        backup?.agreeOnDeletions = { [weak self] in try await self?.agree(as: $0) }
        copies.isGone = { [weak self] in await self?.tidy() }
    }

    // MARK: - What someone does

    public func delete(_ recordings: [Recording]) async throws {
        try await store.delete(recordings, at: now())
        await changed()
    }

    /// Throws `PageStore.TooLate` when its time ended while the person looked at it.
    public func putBack(_ recording: DeletedRecording) async throws {
        do {
            try await store.putBack(recording, at: now())
        } catch let error as PageStore.TooLate {
            await timeIsUp()
            throw error
        }
        await changed()
    }

    public func deleteNow(_ recording: DeletedRecording) async throws {
        try await store.eraseSoon(recording, at: now())
        await changed()
    }

    private func changed() async {
        // What someone deletes leaves the screen first. Erasing can take a while.
        await look()
        await tidy()
        backup?.start()
    }

    // MARK: - What follows

    /// Call it when a recording can't be put back any longer. The server is told, because one that doesn't
    /// read what was left of the time counts it from when it heard.
    public func timeIsUp() async {
        await tidy()
        if isWaitingForServer { backup?.start() }
    }

    /// When the first of what can be put back is over. Nil when there is none.
    public var nextDeadline: Date? { recentlyDeleted.map(\.eraseAfter).min() }

    /// Erases what is due and may go, and looks again at what is left. Call it when time has passed or
    /// the pendant may have said something new.
    public func tidy() async {
        // One after the other, or two would trip over the files the other removes.
        let before = tidying
        let tidying = Task {
            await before?.value
            await tidyOnce()
        }
        self.tidying = tidying
        await tidying.value
    }

    private func tidyOnce() async {
        do {
            try await eraseWhatIsDue()
        } catch {
            // What isn't checked isn't noted as erased, so the next call does it again.
            Self.log.error("Erasing stopped: \(String(describing: error), privacy: .public)")
        }
        // Not in `look`, which also runs just before erasing, when most of this is about to go.
        if let left = try? await store.unfinished(at: now()) { (waitingForPendant, notErasedYet) = left }
        await look()
    }

    /// The words and the sound go first. Pages count as erased only after them, so whatever stops this
    /// in the middle, it starts over.
    private func eraseWhatIsDue() async throws {
        let now = now()
        let deletions = try await store.deletions()
        let deleted = DeletedPages(deletions.filter { $0.undoneAt == nil })
        guard !deleted.isEmpty else {
            try copies.erase(deleted)
            return await cache.keepOut(deleted)
        }
        try await backup?.stopUploadsOfDeletedPages()
        // The server can always send the words of a recording that is put back. Until then they stay
        // readable without it.
        let due = deletions.filter { $0.isDue(at: now) }
        await cache.keepOut(DeletedPages(due))
        try await cache.erase(DeletedPages(due.filter { $0.erasedAt == nil }))
        try copies.erase(DeletedPages(due))
        try await store.eraseDue(due, at: now)
    }

    private static func isAboutTheConnection(_ error: any Error) -> Bool {
        [.notReachable, .notSecure, .deviceRefused, .notPaired, .pairingUnreadable].contains(error as? ServerError)
    }

    /// Reads what is deleted. When the app starts this comes before anything is shown.
    public func look() async {
        let before = hidden
        do {
            let deletions = try await store.deletions()
            all = deletions
            hidden = DeletedPages(deletions.filter { $0.undoneAt == nil })
            recentlyDeleted = try await store.recentlyDeleted(at: now())
            isWaitingForServer = backup != nil && server.serverID != nil && deletions.contains { $0.waitsForServer(at: now()) }
            // Asking again helps only once somebody has upgraded it.
            backup?.hasDeletionsToSend = isWaitingForServer && !serverIsTooOld
        } catch {
            Self.log.error("Could not read what is deleted: \(String(describing: error), privacy: .public)")
        }
        if hidden != before { await listChanged() }
    }

    /// What became of a deleted recording, as far as this phone knows.
    public enum Fate: Sendable {
        case canBePutBack
        /// Its time isn't over, but its sound isn't on this phone, so it isn't in Recently Deleted here.
        case isNotHere
        case isOver
    }

    /// Nil for one that isn't deleted.
    public func fate(of key: RecordingKey) -> Fate? {
        let source = PageStore.Source(deviceID: key.pendantId, storageInstance: key.storageInstance)
        let deletions = all.filter { $0.undoneAt == nil && $0.source == source && $0.pages.contains(key.firstPage) }
        guard !deletions.isEmpty else { return nil }
        if deletions.contains(where: { $0.isDue(at: now()) }) { return .isOver }
        return recentlyDeleted.contains { !Set($0.deletions).isDisjoint(with: deletions) } ? .canBePutBack : .isNotHere
    }

    private func agree(as pairing: ServerConnection.Pairing) async throws {
        let before = try await store.deletions()
        let exchange = DeletionExchange(store: store, server: server, now: now) { [weak self] in await self?.look() }
        let result: Result<Void, any Error>
        do { result = .success(try await exchange.run(as: pairing)) } catch { result = .failure(error) }
        // What was heard before it stopped holds too.
        if try await store.deletions() != before { await tidy() }
        do {
            try result.get()
            serverIsTooOld = false
        } catch ServerError.notFound {
            serverIsTooOld = true
        } catch let error where error is CancellationError || error is BackupStore.ServerRestored || Self.isAboutTheConnection(error) {
            throw error
        } catch {
            // A server that trips over a deletion can still keep pages, and those are the only other copy.
            Self.log.error("The server did not take a deletion: \(String(describing: error), privacy: .public)")
        }
        await look()
    }
}
