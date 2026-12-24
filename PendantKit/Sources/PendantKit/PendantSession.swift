import Foundation

public struct SyncSummary: Equatable, Sendable {
    /// Pages saved for the first time.
    public let newPages: Int
    /// Pages the pendant listed but did not deliver. They stay on the pendant for next time.
    public let missingPages: Int
}

public struct PendantSnapshot: Equatable, Sendable {
    public enum Link: Equatable, Sendable {
        case stopped, searching, connecting, connected
        case problem(LinkProblem)
    }

    public enum Sync: Equatable, Sendable {
        case idle
        case running(done: Int, total: Int)
        case finished(SyncSummary)
        case failed(String)
    }

    public var link = Link.stopped
    public var info: PendantInfo?
    public var storage: PendantStatus.Storage?
    public var battery: PendantBattery?
    public var isListening: Bool?
    public var sync = Sync.idle

    public init() {}
}

/// Talks to one pendant and copies its stored pages into a `PageStore`.
/// Nothing here removes anything from the pendant.
public actor PendantSession {
    public nonisolated let snapshots: AsyncStream<PendantSnapshot>

    private struct Download {
        let source: PageStore.Source
        let wanted: IndexSet
        var received = IndexSet()
        var unsaved: [StoredPage] = []
    }

    private static let pagesPerSave = 50

    private let transport: any PendantTransport
    private let store: PageStore
    private let replyTimeout: Duration
    private let snapshotContinuation: AsyncStream<PendantSnapshot>.Continuation

    private var snapshot = PendantSnapshot() {
        didSet { if snapshot != oldValue { snapshotContinuation.yield(snapshot) } }
    }
    private var assembler = PacketAssembler()
    private var messageIndex: UInt64 = 0
    private var requestID: UInt64 = 0
    private var download: Download?
    /// Set while waiting for the status reply that starts a sync.
    private var syncRequested = false
    private var hasFreshStorage = false
    private var isStarted = false
    private var watchdog: Task<Void, Never>?

    public init(transport: any PendantTransport, store: PageStore, replyTimeout: Duration = .seconds(30)) {
        self.transport = transport
        self.store = store
        self.replyTimeout = replyTimeout
        (snapshots, snapshotContinuation) = AsyncStream.makeStream(bufferingPolicy: .bufferingNewest(1))
    }

    /// Runs until the transport's event stream ends or the task is cancelled.
    public func run() async {
        for await event in transport.events { await handle(event) }
    }

    public func connect() {
        isStarted = true
        transport.start()
    }

    public func disconnect() async {
        isStarted = false
        await endDownload(.idle)
        transport.stop()
        snapshot = PendantSnapshot()
    }

    /// Copies everything on the pendant that is not already saved.
    public func sync() {
        guard snapshot.link == .connected, !syncRequested, download == nil else { return }
        syncRequested = true
        snapshot.sync = .running(done: 0, total: 0)
        if snapshot.info == nil { send(.getDeviceInfo) }
        send(.getDeviceStatus)
        restartWatchdog()
    }

    // MARK: - Events

    private func handle(_ event: TransportEvent) async {
        // Events already queued when the person disconnected.
        guard isStarted else { return }
        switch event {
        case .searching: snapshot.link = .searching
        case .connecting: snapshot.link = .connecting
        case .problem(let problem):
            await loseLink()
            snapshot.link = .problem(problem)
        case .disconnected:
            await loseLink()
            snapshot.link = .searching
        case .ready:
            assembler.reset()
            messageIndex = 0
            snapshot.link = .connected
            // Without the time, the pendant cannot date recordings and may refuse to record.
            send(.setCurrentTime(milliseconds: UInt64(Date.now.timeIntervalSince1970 * 1000)))
            send(.getDeviceInfo)
            sync()
        case .received(let data):
            guard let packet = try? PendantPacket(data), let payload = assembler.add(packet),
                  let message = try? PendantMessage(payload) else { return }
            await handle(message)
        }
    }

    private func handle(_ message: PendantMessage) async {
        switch message {
        case .info(let info):
            snapshot.info = info
            await beginDownloadIfPossible()
        case .status(let status):
            // Unprompted updates can leave parts out, so keep what is already known.
            snapshot.storage = status.storage ?? snapshot.storage
            snapshot.battery = status.battery ?? snapshot.battery
            snapshot.isListening = status.isListening ?? snapshot.isListening
            if syncRequested, status.storage != nil { hasFreshStorage = true }
            await beginDownloadIfPossible()
        case .battery(let battery):
            snapshot.battery = battery
        case .page(let page):
            await receive(page)
        case .other:
            break
        }
    }

    // MARK: - Download

    private func beginDownloadIfPossible() async {
        guard syncRequested, hasFreshStorage, let info = snapshot.info, let storage = snapshot.storage else { return }
        syncRequested = false
        hasFreshStorage = false
        let source = PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
        do {
            var wanted = storage.pages.map { IndexSet(integersIn: $0) } ?? IndexSet()
            let saved = try await store.savedPageIndexes(from: source)
            // Page numbers only grow. If they went backwards the storage was wiped and
            // reused, so a familiar number is not a familiar page.
            if let highest = saved.last, storage.newestPage >= highest { wanted.subtract(saved) }
            guard snapshot.link == .connected else { return }
            guard !wanted.isEmpty else {
                watchdog?.cancel()
                snapshot.sync = .finished(SyncSummary(newPages: 0, missingPages: 0))
                return
            }
            download = Download(source: source, wanted: wanted)
            snapshot.sync = .running(done: 0, total: wanted.count)
            send(.setTransferMode(.download))
            restartWatchdog()
        } catch {
            watchdog?.cancel()
            snapshot.sync = .failed(error.localizedDescription)
        }
    }

    private func receive(_ page: StoredPage) async {
        guard download != nil else { return }
        restartWatchdog()
        // The pendant always starts from its oldest page, so expect some already saved.
        guard download!.wanted.contains(page.index), !download!.received.contains(page.index) else {
            if let last = download!.wanted.last, page.index > last { await finishDownload() }
            return
        }
        download!.received.insert(page.index)
        download!.unsaved.append(page)
        snapshot.sync = .running(done: download!.received.count, total: download!.wanted.count)
        if download!.received.count == download!.wanted.count || page.index == download!.wanted.last {
            await finishDownload()
        } else if download!.unsaved.count >= Self.pagesPerSave {
            do { try await savePages() } catch { await endDownload(.failed(error.localizedDescription)) }
        }
    }

    private func savePages() async throws {
        guard let pages = download?.unsaved, !pages.isEmpty, let source = download?.source else { return }
        download?.unsaved = []
        try await store.save(pages, from: source)
    }

    private func finishDownload() async {
        guard let download else { return }
        await endDownload(.finished(SyncSummary(
            newPages: download.received.count,
            missingPages: download.wanted.count - download.received.count
        )))
    }

    /// Saves what arrived, then puts the pendant back to normal recording.
    private func endDownload(_ outcome: PendantSnapshot.Sync) async {
        watchdog?.cancel()
        syncRequested = false
        hasFreshStorage = false
        guard download != nil else {
            snapshot.sync = outcome
            return
        }
        var outcome = outcome
        do { try await savePages() } catch { outcome = .failed(error.localizedDescription) }
        download = nil
        if snapshot.link == .connected { send(.setTransferMode(.record)) }
        snapshot.sync = outcome
    }

    private func loseLink() async {
        let wasSyncing = download != nil || syncRequested
        snapshot.link = .searching
        await endDownload(wasSyncing ? .failed("The pendant disconnected. Everything received so far is saved.") : snapshot.sync)
    }

    private func restartWatchdog() {
        watchdog?.cancel()
        watchdog = Task { [replyTimeout] in
            try? await Task.sleep(for: replyTimeout)
            guard !Task.isCancelled else { return }
            await self.endDownload(.failed("The pendant stopped responding. Everything received so far is saved."))
        }
    }

    private func send(_ command: PendantCommand) {
        requestID += 1
        transport.send(command.encoded(messageIndex: messageIndex, requestID: requestID))
        messageIndex += 1
    }
}
