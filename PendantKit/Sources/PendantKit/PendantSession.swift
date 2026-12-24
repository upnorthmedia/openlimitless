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
        let saved: IndexSet
        let wanted: IndexSet
        /// Everything the pendant will send. It resends saved pages before it gets to new ones.
        let offered: Range<Int>
        /// The page the pendant was still writing when the download began.
        let openPage: Int
        var received = IndexSet()
        var unsaved: [StoredPage] = []

        var progress: PendantSnapshot.Sync {
            .running(done: received.intersection(IndexSet(integersIn: offered)).count, total: offered.count)
        }

        var remaining: Int { wanted.count - received.intersection(wanted).count }

        /// A download starts with an unfinished copy of the newest page, out of order. Saving
        /// it could hide the finished page later, so it only counts when the stream gets there.
        func isEarlyCopy(_ index: Int) -> Bool {
            index >= openPage && !received.intersects(integersIn: (index - 8)..<index)
        }
    }

    private static let pagesPerSave = 50

    private let transport: any PendantTransport
    private let store: PageStore
    private let replyTimeout: Duration
    private let quietTimeout: Duration
    private let snapshotContinuation: AsyncStream<PendantSnapshot>.Continuation

    private var snapshot = PendantSnapshot() {
        didSet { if snapshot != oldValue { snapshotContinuation.yield(snapshot) } }
    }
    private var assembler = PacketAssembler()
    private var messageIndex: UInt64 = 0
    private var requestID = PendantCommand.pairingRequestID
    private var download: Download?
    /// Set while waiting for the status reply that starts a sync.
    private var syncRequested = false
    private var hasFreshStorage = false
    private var isStarted = false
    private var watchdog: Task<Void, Never>?

    /// - Parameters:
    ///   - replyTimeout: How long to wait for the pendant to start answering.
    ///   - quietTimeout: How long a silence ends a download. The pendant does not say when it is done.
    public init(
        transport: any PendantTransport, store: PageStore,
        replyTimeout: Duration = .seconds(30), quietTimeout: Duration = .seconds(10)
    ) {
        self.transport = transport
        self.store = store
        self.replyTimeout = replyTimeout
        self.quietTimeout = quietTimeout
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
            messageIndex = PendantCommand.firstMessageIndexAfterReady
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
            let saved = try await store.savedPageIndexes(from: source)
            var wanted = IndexSet()
            if let pages = storage.pages {
                wanted.insert(integersIn: pages.lowerBound..<pages.upperBound)
                wanted.subtract(saved)
            }
            guard snapshot.link == .connected else { return }
            guard let pages = storage.pages, !wanted.isEmpty else {
                watchdog?.cancel()
                snapshot.sync = .finished(SyncSummary(newPages: 0, missingPages: 0))
                return
            }
            let started = Download(
                source: source, saved: saved, wanted: wanted,
                offered: pages.lowerBound..<pages.upperBound, openPage: pages.upperBound
            )
            download = started
            snapshot.sync = started.progress
            send(.setTransferMode(.download))
            restartWatchdog()
        } catch {
            watchdog?.cancel()
            snapshot.sync = .failed(error.localizedDescription)
        }
    }

    private func receive(_ page: StoredPage) async {
        guard var current = download else { return }
        restartWatchdog()
        guard !current.isEarlyCopy(page.index), current.received.insert(page.index).inserted else { return }
        // Keep pages finished since the download began too: the pendant may not offer them again.
        if !current.saved.contains(page.index) { current.unsaved.append(page) }
        download = current
        snapshot.sync = current.progress
        if current.remaining == 0 {
            await finishDownload()
        } else if current.unsaved.count >= Self.pagesPerSave {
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
            newPages: download.received.subtracting(download.saved).count,
            missingPages: download.remaining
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
        watchdog = Task { [timeout = download == nil ? replyTimeout : quietTimeout] in
            try? await Task.sleep(for: timeout)
            guard !Task.isCancelled else { return }
            await self.handleSilence()
        }
    }

    private func handleSilence() async {
        if let download, !download.received.isEmpty {
            await finishDownload()
        } else {
            await endDownload(.failed("The pendant stopped responding. Try syncing again."))
        }
    }

    private func send(_ command: PendantCommand) {
        requestID += 1
        transport.send(command.encoded(messageIndex: messageIndex, requestID: requestID))
        messageIndex += 1
    }
}
