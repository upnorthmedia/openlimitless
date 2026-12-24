import Foundation
import os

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

/// Talks to one pendant and moves its stored pages into a `PageStore`: pages are copied,
/// and the pendant is told to free them only once the store proves it holds them.
public actor PendantSession {
    public nonisolated let snapshots: AsyncStream<PendantSnapshot>

    private struct Download {
        let source: PageStore.Source
        /// Pages with any copy on the phone when the download began.
        let saved: IndexSet
        /// Finished pages the store cannot vouch for yet. The download is over once they arrive.
        let needed: IndexSet
        /// Every finished page the pendant reported.
        let offered: Range<Int>
        /// The page the pendant was still writing when the download began.
        let openPage: Int
        var received = IndexSet()
        var unsaved: [StoredPage] = []
        var savedSinceFreeing = 0
        /// Set once copying is over and only freeing the pendant's storage is left.
        var isCopied = false
        /// Why freeing stopped during this download, to report when it ends.
        var freeingProblem: String?

        var progress: PendantSnapshot.Sync {
            .running(done: received.intersection(needed).count, total: needed.count)
        }

        var remaining: Int { needed.count - received.intersection(needed).count }

        var outcome: PendantSnapshot.Sync {
            if let freeingProblem { return .failed(freeingProblem) }
            return .finished(SyncSummary(
                newPages: received.subtracting(saved).count,
                missingPages: IndexSet(integersIn: offered).subtracting(saved).subtracting(received).count
            ))
        }

        /// A download starts with an unfinished copy of the newest page, out of order. Saving
        /// it could hide the finished page later, so it only counts when the stream gets there.
        func isEarlyCopy(_ index: Int) -> Bool {
            index >= openPage && !received.intersects(integersIn: (index - 8)..<index)
        }
    }

    /// One exchange about freeing storage. The pendant is asked who it is and what it holds
    /// right now, and only answers to those two requests are acted on.
    private struct FreeingRound {
        struct Request {
            let id: UInt64
            let proof: VerifiedPages
            var wasAccepted = false
        }

        let infoRequest: UInt64
        let statusRequest: UInt64
        var info: PendantInfo?
        /// What the pendant was told to free just before. Its answers have to fit.
        var sent: Request?
    }

    private enum FreeingPause {
        /// The pendant did not answer about freeing. Each further try would hold a sync up.
        case untilReconnected
        /// The pendant answered in a way this app does not understand.
        case untilAppRestarts
    }

    private static let pagesPerSave = 50
    /// A long download frees storage as it goes, so a dropped link does not start it over.
    private static let pagesPerFreeing = 250
    private static let log = Logger(subsystem: "PendantKit", category: "freeing")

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
    private var freeing: FreeingRound?
    /// The last page the pendant was told to free on this connection. Its storage report
    /// can lag behind, and the same request is never sent twice.
    private var freedThrough: Int?
    private var freeingPause: FreeingPause?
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

    /// Copies everything on the pendant that is not already saved, then frees what is.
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
            // A pendant wiped since the last connection numbers its pages from the start
            // again, so the sync asks who it is before trusting any page number.
            snapshot.info = nil
            freedThrough = nil
            if freeingPause == .untilReconnected { freeingPause = nil }
            // Without the time, the pendant cannot date recordings and may refuse to record.
            send(.setCurrentTime(milliseconds: UInt64(Date.now.timeIntervalSince1970 * 1000)))
            sync()
        case .received(let data):
            guard let packet = try? PendantPacket(data), let payload = assembler.add(packet),
                  let message = try? PendantMessage(payload) else { return }
            await handle(message, answering: try? PendantResponse(payload))
        }
    }

    private func handle(_ message: PendantMessage, answering response: PendantResponse?) async {
        if let response, response.requestID == freeing?.sent?.id {
            guard !response.isRefusal else { return await stopFreeing("it refused the request") }
            freeing?.sent?.wasAccepted = true
        }
        switch message {
        case .info(let info):
            snapshot.info = info
            if let response, response.requestID == freeing?.infoRequest { freeing?.info = info }
            await beginDownloadIfPossible()
        case .status(let status):
            // Unprompted updates can leave parts out, so keep what is already known.
            snapshot.storage = status.storage ?? snapshot.storage
            snapshot.battery = status.battery ?? snapshot.battery
            snapshot.isListening = status.isListening ?? snapshot.isListening
            if syncRequested, status.storage != nil { hasFreshStorage = true }
            if let response, response.requestID == freeing?.statusRequest, let storage = status.storage {
                await free(holding: storage)
            }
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
            let proven = try await store.provenPageIndexes(from: source)
            guard snapshot.link == .connected else { return }
            let offered = storage.pages.map { $0.lowerBound..<$0.upperBound } ?? 0..<0
            let needed = IndexSet(integersIn: offered).subtracting(proven)
            // With nothing to fetch, the pendant may still hold saved pages it can free.
            guard !needed.isEmpty || (offered.count > PageStore.pagesKeptOnPendant && freeingPause == nil) else {
                watchdog?.cancel()
                snapshot.sync = .finished(SyncSummary(newPages: 0, missingPages: 0))
                return
            }
            let started = Download(
                source: source, saved: saved, needed: needed, offered: offered, openPage: offered.upperBound
            )
            download = started
            snapshot.sync = started.progress
            // Storage is freed from download mode, the way the pendant's own app did it.
            send(.setTransferMode(.download))
            restartWatchdog()
            if needed.isEmpty { await finishDownload() }
        } catch {
            watchdog?.cancel()
            snapshot.sync = .failed(error.localizedDescription)
        }
    }

    private func receive(_ page: StoredPage) async {
        guard var current = download, !current.isCopied else { return }
        restartWatchdog()
        guard !current.isEarlyCopy(page.index), current.received.insert(page.index).inserted else { return }
        // A finished page is saved even when a copy exists: the store only vouches for copies
        // that arrived after the pendant had finished the page. Pages finished since the
        // download began are kept too, because the pendant may not offer them again.
        if page.index < current.openPage || !current.saved.contains(page.index) { current.unsaved.append(page) }
        download = current
        snapshot.sync = current.progress
        if current.remaining == 0 {
            await finishDownload()
        } else if current.unsaved.count >= Self.pagesPerSave {
            do { try await savePages() } catch { return await endDownload(.failed(error.localizedDescription)) }
            // The store was awaited, so the download may have been ended in the meantime.
            guard let download, !download.isCopied else { return }
            restartWatchdog()
            if download.savedSinceFreeing >= Self.pagesPerFreeing { beginFreeing() }
        }
    }

    /// Stops the watchdog, because a slow disk is not the pendant going quiet. Callers
    /// start it again if they still expect to hear from the pendant.
    private func savePages() async throws {
        guard let current = download, !current.unsaved.isEmpty else { return }
        download?.unsaved = []
        watchdog?.cancel()
        try await store.save(current.unsaved, from: current.source, finishedBefore: current.openPage)
        download?.savedSinceFreeing += current.unsaved.count
    }

    /// Copying is over. Saves what is left, then frees what the pendant no longer needs.
    private func finishDownload() async {
        guard download?.isCopied == false else { return }
        download?.isCopied = true
        do { try await savePages() } catch { return await endDownload(.failed(error.localizedDescription)) }
        // The store was awaited, so the download may have been ended in the meantime.
        guard let current = download else { return }
        beginFreeing()
        if freeing == nil { await endDownload(current.outcome) } else { restartWatchdog() }
    }

    // MARK: - Freeing storage

    /// Starts a round unless one is running. The pendant's answers continue it in `free`.
    private func beginFreeing() {
        guard snapshot.link == .connected, freeingPause == nil, freeing == nil else { return }
        download?.savedSinceFreeing = 0
        freeing = askWhatThePendantHolds()
    }

    private func askWhatThePendantHolds(after sent: FreeingRound.Request? = nil) -> FreeingRound {
        FreeingRound(infoRequest: send(.getDeviceInfo), statusRequest: send(.getDeviceStatus), sent: sent)
    }

    /// The pendant answered both questions of the round. Checks that the last request did
    /// what was expected, then frees whatever the store can prove is saved.
    private func free(holding storage: PendantStatus.Storage) async {
        guard let round = freeing, let info = round.info else { return await endFreeing() }
        if let sent = round.sent {
            // The pendant can take a while to report freed pages as gone, so an oldest page
            // anywhere up to the first one kept is fine once it has accepted the request.
            // Beyond that, it freed pages nobody proved were saved.
            let freed = sent.proof.pages
            let source = PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
            guard sent.wasAccepted || storage.oldestPage == freed.upperBound + 1,
                  sent.proof.source == source, storage.newestPage > freed.upperBound,
                  (freed.lowerBound...freed.upperBound + 1).contains(storage.oldestPage) else {
                return await stopFreeing("its answer does not fit the request to free \(freed)")
            }
            Self.log.notice("Pendant now holds pages \(storage.oldestPage)...\(storage.newestPage)")
            // While pages are still arriving, the next batch of them starts the next round.
            guard download?.isCopied == true else { return await endFreeing() }
        }
        do {
            // Checking the disk can take a while, and the pendant has nothing to say meanwhile.
            watchdog?.cancel()
            let proof = try await store.pagesSafeToFree(on: info, holding: storage)
            // The store was awaited, so this round may have been ended in the meantime.
            guard freeing?.statusRequest == round.statusRequest, snapshot.link == .connected else { return }
            restartWatchdog()
            guard let proof, proof.pages.upperBound > freedThrough ?? .min else { return await endFreeing() }
            Self.log.notice("Freeing pendant pages \(proof.pages.lowerBound)...\(proof.pages.upperBound)")
            freedThrough = proof.pages.upperBound
            freeing = askWhatThePendantHolds(after: FreeingRound.Request(id: send(.freeStorage(proof)), proof: proof))
        } catch {
            guard freeing?.statusRequest == round.statusRequest else { return }
            await endDownload(.failed(error.localizedDescription))
        }
    }

    /// The round is over. If copying is over too, so is the sync.
    private func endFreeing() async {
        freeing = nil
        if let download, download.isCopied { await endDownload(download.outcome) }
    }

    private func stopFreeing(_ reason: String) async {
        Self.log.error("Stopped freeing pendant storage: \(reason, privacy: .public)")
        freeingPause = .untilAppRestarts
        download?.freeingProblem = "Recordings are saved, but the pendant's storage could not be cleared."
        await endFreeing()
    }

    /// Saves what arrived, then puts the pendant back to normal recording.
    private func endDownload(_ outcome: PendantSnapshot.Sync) async {
        watchdog?.cancel()
        syncRequested = false
        hasFreshStorage = false
        freeing = nil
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
        if let download, download.isCopied {
            // Everything is copied. The pendant did not answer about freeing, so that waits.
            freeingPause = freeingPause ?? .untilReconnected
            await endDownload(download.outcome)
        } else if let download, !download.received.isEmpty {
            await finishDownload()
        } else {
            await endDownload(.failed("The pendant stopped responding. Try syncing again."))
        }
    }

    /// Returns the request's ID, which the pendant repeats in its answer.
    @discardableResult private func send(_ command: PendantCommand) -> UInt64 {
        requestID += 1
        transport.send(command.encoded(messageIndex: messageIndex, requestID: requestID))
        messageIndex += 1
        return requestID
    }
}
