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
    public var sync = Sync.idle {
        didSet {
            guard case .running = oldValue else { return }
            if case .running = sync { return }
            syncsEnded += 1
        }
    }
    /// What the pendant kept leaving out, as of the last download that ended.
    public var heldUp: HeldUpAudio?
    /// Counts pages saved after their sync had ended. A new number means that what is saved
    /// changed although no sync ended.
    public var pagesSavedLate = 0
    /// iOS keeps ending the link, and only restarting the iPhone stops that.
    public var isInterrupted = false
    /// When a sync last finished, or the pendant last had nothing new since then, which the history leaves out.
    public var lastSyncedAt: Date?
    /// When the pendant last said how full its battery is.
    public var batteryAsOf: Date?
    /// How many syncs have ended, however they did. It tells a new one that failed from the one before.
    public fileprivate(set) var syncsEnded = 0

    public init() {}
}

/// How soon after a sync the pendant's own updates may start another.
///
/// A download makes the pendant send everything it holds, from its oldest page. That is
/// little while freeing keeps up, and a great deal when it cannot, so the rest grows
/// with how long the last sync took.
public struct UpdatePacing: Sendable {
    public var minimumRest: Duration
    public var restPerSyncDuration: Double

    public init(minimumRest: Duration = .seconds(60), restPerSyncDuration: Double = 10) {
        self.minimumRest = minimumRest
        self.restPerSyncDuration = restPerSyncDuration
    }

    func rest(after sync: Duration) -> Duration {
        max(minimumRest, sync * restPerSyncDuration)
    }
}

/// Talks to one pendant and moves its stored pages into a `PageStore`: pages are copied,
/// and the pendant is told to free them only once the store proves it holds them.
public actor PendantSession {
    public nonisolated let snapshots: AsyncStream<PendantSnapshot>

    /// A sync that has asked the pendant who it is and what it holds, and has not heard.
    private struct Request {
        var trigger: SyncTrigger
        let startedAt: Date
        let clockStart: ContinuousClock.Instant
        var inBackground: Bool
        let infoRequest: UInt64
        let statusRequest: UInt64
        var info: PendantInfo?
        var storage: PendantStatus.Storage?
        /// Reports that came since and name no request. They can be updates the pendant
        /// sent on its own, so they count only once it has had its time to name an answer.
        var unnamedInfo: PendantInfo?
        var unnamedStorage: PendantStatus.Storage?
        /// Set while the store is read to work out what to fetch. The request stays in
        /// place meanwhile, so nothing else starts a sync or acts on a second answer.
        var isBeginning = false

        mutating func hear(_ info: PendantInfo, answering response: PendantResponse?) {
            guard let response else { return unnamedInfo = info }
            if response.requestID == infoRequest { self.info = info }
        }

        mutating func hear(_ storage: PendantStatus.Storage, answering response: PendantResponse?) {
            guard let response else { return unnamedStorage = storage }
            if response.requestID == statusRequest { self.storage = storage }
        }
    }

    private struct Download {
        /// This sync's entry in the history, when one is kept.
        let record: UUID?
        let clockStart: ContinuousClock.Instant
        /// The pendant's oldest page when the download began.
        let oldestPage: Int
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
        /// Set once the pendant has sent any page for it, even the early copy of its newest.
        var hasStarted = false
        /// What the app had dropped before the download began.
        let droppedBefore: Int
        /// Set when pages stop coming too soon, until another one comes.
        var stop: Stop?
        /// See `DownloadReport.stoppedAt`.
        var stoppedAt: Int?
        var hasNotedMisses = false

        var progress: PendantSnapshot.Sync {
            .running(done: received.intersection(needed).count, total: needed.count)
        }

        var remaining: Int { needed.count - received.intersection(needed).count }

        /// The first page after those that arrived, or nil once the last finished page has.
        var nextPage: Int? {
            let next = received.last.map { $0 + 1 } ?? offered.lowerBound
            return offered.contains(next) ? next : nil
        }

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

    /// Pages stopped coming before the last one. Only the pendant's answers to these two
    /// requests tell one that stops at a page from one that is gone.
    private struct Stop {
        let infoRequest: UInt64
        let statusRequest: UInt64
        var info: PendantInfo?
        var storage: PendantStatus.Storage?
    }

    /// One exchange about freeing storage. The pendant is asked who it is and what it holds
    /// right now, and only answers to those two requests are acted on.
    private struct FreeingRound {
        struct Request {
            let id: UInt64
            let proof: VerifiedPages
            var wasAccepted = false

            /// Whether a pendant that got this request can hold what these answers say.
            func fits(_ info: PendantInfo, holding storage: PendantStatus.Storage) -> Bool {
                // The pendant can take a while to report freed pages as gone, so an oldest page
                // anywhere up to the first one kept is fine once it has accepted the request.
                // Beyond that, it freed pages nobody proved were saved.
                let freed = proof.pages
                let source = PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
                return (wasAccepted || storage.oldestPage == freed.upperBound + 1)
                    && proof.source == source && storage.newestPage > freed.upperBound
                    && (freed.lowerBound...freed.upperBound + 1).contains(storage.oldestPage)
            }
        }

        let infoRequest: UInt64
        let statusRequest: UInt64
        var info: PendantInfo?
        /// What the pendant was told to free just before. Its answers have to fit.
        var sent: Request?
    }

    /// The newest time the app asked who the pendant is and what it holds. Its two answers, in either
    /// order, count together only while whatever asked still waits for them. The answer about pages names
    /// no pendant, so one that was wiped between the two can't be told apart: the wait only keeps that short.
    private struct Question {
        let infoRequest: UInt64
        let statusRequest: UInt64
        var info: PendantInfo?
        var storage: PendantStatus.Storage?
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
    private static let syncLog = Logger(subsystem: "PendantKit", category: "sync")

    private let transport: any PendantTransport
    private let store: PageStore
    private let history: SyncHistory?
    private let pacing: UpdatePacing
    private let replyTimeout: Duration
    private let quietTimeout: Duration
    private let now: @Sendable () -> Date
    private let snapshotContinuation: AsyncStream<PendantSnapshot>.Continuation

    private var snapshot = PendantSnapshot() {
        didSet { if snapshot != oldValue { snapshotContinuation.yield(snapshot) } }
    }
    private var assembler = PacketAssembler()
    /// Messages dropped because they could not be decoded.
    private var undecodable = 0
    /// See `DownloadReport.connection`.
    private var connection: Int?
    /// Set from `ready` until the link is lost.
    private var hasLink = false
    private var messageIndex: UInt64 = 0
    private var requestID = PendantCommand.pairingRequestID
    private var download: Download?
    /// The last download on this connection, for pages that come after it.
    private var endedDownload: Download?
    /// Pages that came late and left nothing on the drive that says so, until the store knows.
    private var lostArrivals: [PageStore.Source: IndexSet] = [:]
    private var freeing: FreeingRound?
    /// The last page the pendant was told to free on this connection. Its storage report
    /// can lag behind, and the same request is never sent twice.
    private var freedThrough: Int?
    private var freeingPause: FreeingPause?
    private var request: Request?
    /// Nil once both answers came, or one that can't be trusted.
    private var question: Question?
    /// The page the pendant was writing when a sync last heard what it holds, on this
    /// connection. A report that names a later page means pages have finished since.
    private var lastOpenPage: Int?
    private var lastSync: (endedAt: ContinuousClock.Instant, took: Duration)?
    private var isInBackground = false
    /// Set when iOS starts the app again and hands its pendant back, until the link is up.
    private var linkWasRestored = false
    private var isStarted = false
    private var watchdog: Task<Void, Never>?

    /// - Parameters:
    ///   - replyTimeout: How long to wait for the pendant to start answering.
    ///   - quietTimeout: How long a silence ends a download. The pendant does not say when it is done.
    ///   - history: Where each sync is noted, if anywhere.
    ///   - now: The time a page is noted as missed.
    public init(
        transport: any PendantTransport, store: PageStore,
        replyTimeout: Duration = .seconds(30), quietTimeout: Duration = .seconds(10),
        history: SyncHistory? = nil, updatePacing: UpdatePacing = UpdatePacing(),
        now: @escaping @Sendable () -> Date = { .now }
    ) {
        self.transport = transport
        self.store = store
        self.history = history
        pacing = updatePacing
        self.replyTimeout = replyTimeout
        self.quietTimeout = quietTimeout
        self.now = now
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
        hasLink = false
        await endDownload(.idle)
        transport.stop()
        var nothingKnown = PendantSnapshot()
        nothingKnown.syncsEnded = snapshot.syncsEnded
        snapshot = nothingKnown
    }

    /// Each sync notes in the history whether anyone could see the app when it started.
    public func setInBackground(_ inBackground: Bool) {
        isInBackground = inBackground
    }

    /// Copies everything on the pendant that is not already saved, then frees what is.
    /// - Returns: How many syncs had ended before this one, or before the running one it joins. It is over once
    ///   the snapshot says more. Nil without a pendant to sync with.
    @discardableResult
    public func sync(_ trigger: SyncTrigger = .manual) -> Int? {
        guard snapshot.link == .connected else { return nil }
        guard download == nil else { return snapshot.syncsEnded }
        if let waiting = request {
            // The pendant has been asked already. A sync someone is watching takes over
            // one its own update started, which shows nothing until it has pages to copy.
            if waiting.trigger == .pendantUpdate, trigger != .pendantUpdate {
                request?.trigger = trigger
                request?.inBackground = isInBackground
                snapshot.sync = .running(done: 0, total: 0)
            }
            return snapshot.syncsEnded
        }
        if trigger != .pendantUpdate { snapshot.sync = .running(done: 0, total: 0) }
        // Both are asked every time: the download begins from the answers to these two
        // requests, not from whatever the pendant said before.
        let question = ask()
        request = Request(
            trigger: trigger, startedAt: .now, clockStart: .now, inBackground: isInBackground,
            infoRequest: question.infoRequest, statusRequest: question.statusRequest
        )
        restartWatchdog()
        return snapshot.syncsEnded
    }

    // MARK: - Events

    private func handle(_ event: TransportEvent) async {
        guard isStarted else {
            // Already queued when the person disconnected. A page has come all the same.
            if case .received(let data) = event, case .page(let page) = read(data)?.message { store.pageCame(page.index, from: nil) }
            return
        }
        switch event {
        case .searching: snapshot.link = .searching
        case .connecting: snapshot.link = .connecting
        case .problem(let problem):
            await loseLink()
            snapshot.link = .problem(problem)
        case .disconnected:
            await loseLink()
            snapshot.link = .searching
        case .startingOver:
            await loseLink(isStillUp: true)
        case .interrupted(let isInterrupted):
            snapshot.isInterrupted = isInterrupted
        case .restored:
            linkWasRestored = true
        case .ready:
            assembler.reset()
            messageIndex = PendantCommand.firstMessageIndexAfterReady
            snapshot.link = .connected
            // A pendant wiped since the last connection numbers its pages from the start
            // again, so the sync asks who it is before trusting any page number.
            snapshot.info = nil
            question = nil
            snapshot.heldUp = nil
            if !hasLink { connection = linkWasRestored ? nil : Int(now().timeIntervalSince1970 * 1000) }
            hasLink = true
            freedThrough = nil
            lastOpenPage = nil
            endedDownload = nil
            if freeingPause == .untilReconnected { freeingPause = nil }
            // Without the time, the pendant cannot date recordings and may refuse to record.
            send(.setCurrentTime(milliseconds: UInt64(Date.now.timeIntervalSince1970 * 1000)))
            sync(linkWasRestored ? .restored : .connected)
            linkWasRestored = false
        case .received(let data):
            guard let (message, response) = read(data) else { return }
            await handle(message, answering: response)
        }
    }

    private func note(_ battery: PendantBattery) {
        snapshot.battery = battery
        snapshot.batteryAsOf = now()
    }

    /// The message that a packet completes, if it does.
    private func read(_ data: Data) -> (message: PendantMessage, response: PendantResponse?)? {
        do {
            guard let payload = assembler.add(try PendantPacket(data)) else { return nil }
            let message = try PendantMessage(payload)
            do { return (message, try PendantResponse(payload)) } catch {
                undecodable += 1
                return (message, nil)
            }
        } catch {
            undecodable += 1
            return nil
        }
    }

    private func handle(_ message: PendantMessage, answering response: PendantResponse?) async {
        if let response, response.requestID == freeing?.sent?.id {
            guard !response.isRefusal else { return await stopFreeing("it refused the request") }
            freeing?.sent?.wasAccepted = true
        }
        if let response { await noteWhatIsGone(message, answering: response) }
        guard isStarted else { return }
        switch message {
        case .info(let info):
            snapshot.info = info
            request?.hear(info, answering: response)
            if let response, response.requestID == freeing?.infoRequest { freeing?.info = info }
            if let response, response.requestID == download?.stop?.infoRequest {
                download?.stop?.info = info
                await endStoppedDownload()
            }
            await beginDownloadIfPossible()
        case .status(let status):
            // Unprompted updates can leave parts out, so keep what is already known.
            snapshot.storage = status.storage ?? snapshot.storage
            if let battery = status.battery { note(battery) }
            snapshot.isListening = status.isListening ?? snapshot.isListening
            if let storage = status.storage { request?.hear(storage, answering: response) }
            if let response, response.requestID == freeing?.statusRequest, let storage = status.storage {
                await free(holding: storage)
            }
            if let response, response.requestID == download?.stop?.statusRequest, let storage = status.storage {
                download?.stop?.storage = storage
                await endStoppedDownload()
            }
            await beginDownloadIfPossible()
            if response == nil { pendantSpoke(holding: status.storage) }
        case .battery(let battery):
            note(battery)
            if response == nil { pendantSpoke(holding: nil) }
        case .page(let page):
            await receive(page)
        case .other:
            break
        }
    }

    /// Tells the store what the pendant holds, so that it can erase deleted pages which are gone from there.
    /// A report that names no request counts for nothing here.
    private func noteWhatIsGone(_ message: PendantMessage, answering response: PendantResponse) async {
        guard var asked = question, [asked.infoRequest, asked.statusRequest].contains(response.requestID) else { return }
        guard isAwaited(asked) else { return question = nil }
        // An answer that is refused, or that contradicts the one before it, shows nothing.
        guard !response.isRefusal else { return question = nil }
        switch message {
        case .info(let info) where response.requestID == asked.infoRequest:
            guard asked.info == nil || asked.info == info else { return question = nil }
            asked.info = info
        case .status(let status) where response.requestID == asked.statusRequest:
            guard let storage = status.storage, asked.storage == nil || asked.storage == storage else { return question = nil }
            asked.storage = storage
        default:
            return question = nil
        }
        question = asked
        guard let info = asked.info, let storage = asked.storage else { return }
        question = nil
        // `free` stops over the same answers.
        if let sent = freeing?.sent, !sent.fits(info, holding: storage) { return }
        do {
            try await store.heard(storage, from: .init(deviceID: info.deviceID, storageInstance: info.storageInstance))
        } catch {
            // Deleted pages stay hidden until a later answer is noted.
            Self.syncLog.error("Could not note what the pendant holds: \(error.localizedDescription, privacy: .public)")
        }
    }

    /// Whether the sync, the stopped download or the freeing round that asked still waits. Once it gave up
    /// or went on without the answers, a late one may be from after the pendant was wiped.
    private func isAwaited(_ question: Question) -> Bool {
        if let request, !request.isBeginning, request.statusRequest == question.statusRequest { return true }
        if let download, !download.isCopied, download.stop?.statusRequest == question.statusRequest { return true }
        return freeing?.statusRequest == question.statusRequest
    }

    // MARK: - Starting by itself

    /// The pendant said something nobody asked for. In the background nothing else wakes
    /// this app, so it is the moment to ask whether pages have finished since the last sync.
    ///
    /// Nothing is copied or freed because of the report itself: it may be old, and it can leave
    /// out what the pendant holds. It only makes the app send its own request.
    private func pendantSpoke(holding storage: PendantStatus.Storage?) {
        guard snapshot.link == .connected, request == nil, download == nil else { return }
        if let storage, !hasFinishedPages(storage) { return foundNothingNew() }
        if let lastSync, ContinuousClock.now - lastSync.endedAt < pacing.rest(after: lastSync.took) { return }
        Self.syncLog.notice("The pendant's own update starts a sync")
        sync(.pendantUpdate)
    }

    /// No page has finished since the last sync asked. If that one failed, it can have left pages behind.
    private func foundNothingNew() {
        if case .finished = snapshot.sync { snapshot.lastSyncedAt = now() }
    }

    private func hasFinishedPages(_ storage: PendantStatus.Storage) -> Bool {
        guard let pages = storage.pages else { return false }
        // The newest page it holds is the one it is writing.
        guard let lastOpenPage else { return pages.count > 1 }
        return pages.upperBound > lastOpenPage
    }

    // MARK: - Download

    private func beginDownloadIfPossible() async {
        guard let waiting = request, !waiting.isBeginning,
              let info = waiting.info, let storage = waiting.storage else { return }
        let hasNews = hasFinishedPages(storage)
        lastOpenPage = storage.pages?.upperBound
        // The pendant sends everything it holds on each download, so its own updates
        // only start one for pages that have finished since the last.
        guard hasNews || waiting.trigger != .pendantUpdate else {
            watchdog?.cancel()
            request = nil
            foundNothingNew()
            return syncEnded(since: waiting.clockStart)
        }
        request?.isBeginning = true
        let source = PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
        do {
            let saved = try await store.savedPageIndexes(from: source)
            let offered = storage.pages.map { $0.lowerBound..<$0.upperBound } ?? 0..<0
            let needed = IndexSet(integersIn: offered).subtracting(try await store.provenPageIndexes(from: source, in: offered))
            if !needed.isEmpty { try await store.downloadBegins(from: source) }
            // The store was awaited. If the link went or the person disconnected in the
            // meantime, that ended this sync and noted why.
            guard let waiting = request, waiting.isBeginning else { return }
            request = nil
            // With nothing to fetch, the pendant may still hold saved pages it can free.
            guard !needed.isEmpty || (offered.count > PageStore.pagesKeptOnPendant && freeingPause == nil) else {
                watchdog?.cancel()
                snapshot.heldUp = nil
                snapshot.lastSyncedAt = now()
                // A look the pendant's own update started that found nothing is not a sync.
                if waiting.trigger == .pendantUpdate { return syncEnded(since: waiting.clockStart) }
                snapshot.sync = .finished(SyncSummary(newPages: 0, missingPages: 0))
                return end(waiting, .finished(missingPages: 0))
            }
            let record = history.map { history in
                let record = SyncRecord(
                    id: UUID(), startedAt: waiting.startedAt, trigger: waiting.trigger, inBackground: waiting.inBackground
                )
                history.add(record)
                return record.id
            }
            // The pendant can number its messages the same way again. What is left of an old one
            // must not complete a new one, or hide that it was incomplete too.
            assembler.reset()
            let started = Download(
                record: record, clockStart: waiting.clockStart, oldestPage: storage.oldestPage,
                source: source, saved: saved, needed: needed, offered: offered, openPage: offered.upperBound,
                droppedBefore: undecodable + assembler.dropped
            )
            download = started
            snapshot.sync = started.progress
            // Storage is freed from download mode, the way the pendant's own app did it.
            send(.setTransferMode(.download))
            restartWatchdog()
            if needed.isEmpty { await finishDownload() }
        } catch {
            guard let waiting = request, waiting.isBeginning else { return }
            request = nil
            watchdog?.cancel()
            snapshot.sync = .failed(error.localizedDescription)
            end(waiting, .failed(error.localizedDescription))
        }
    }

    private func receive(_ page: StoredPage) async {
        // A page is proof for one pendant only, and only until that pendant is erased.
        guard let source = (download ?? endedDownload)?.source, isConnected(to: source) else {
            return store.pageCame(page.index, from: nil)
        }
        guard var current = download, !current.isCopied else {
            store.pageCame(page.index, from: source)
            return await receiveLate(page)
        }
        restartWatchdog()
        current.hasStarted = true
        download = current
        guard !current.isEarlyCopy(page.index), current.received.insert(page.index).inserted else { return }
        // A finished page is saved even when a copy exists: the store only vouches for copies
        // that arrived after the pendant had finished the page. Pages finished since the
        // download began are kept too, because the pendant may not offer them again.
        if page.index < current.openPage || !current.saved.contains(page.index) { current.unsaved.append(page) }
        current.stop = nil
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

    /// By what the pendant itself said last on this link.
    private func isConnected(to source: PageStore.Source) -> Bool {
        guard snapshot.link == .connected, let info = snapshot.info else { return false }
        return PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance) == source
    }

    /// A page can come once its download no longer waits for it. It has arrived then, so it must not
    /// count as missed.
    private func receiveLate(_ page: StoredPage) async {
        guard var late = download ?? endedDownload, late.needed.contains(page.index),
              late.received.insert(page.index).inserted else { return }
        late.unsaved.append(page)
        // `endDownload` still has to run, or to finish, and sees to it.
        guard download == nil else { return download = late }
        endedDownload = late
        await saveLatePages()
    }

    /// Saves pages that came after their sync was noted, and corrects what that sync said.
    private func saveLatePages() async {
        guard let late = endedDownload, !late.unsaved.isEmpty else { return }
        endedDownload?.unsaved = []
        let pages = IndexSet(late.unsaved.map(\.index))
        var outcome = late.outcome, saved = late.unsaved, heldUp: HeldUpAudio?, isNoted = true
        // Before they are saved, because pages that can't be have arrived too.
        do { try await store.noteArrival(of: pages, from: late.source) } catch {
            Self.syncLog.error("Could not note a page that came late: \(error.localizedDescription, privacy: .public)")
            isNoted = false
        }
        do { try await store.save(late.unsaved, from: late.source, finishedBefore: late.openPage) } catch {
            Self.syncLog.error("Could not save a page that came late: \(error.localizedDescription, privacy: .public)")
            if !isNoted { lostArrivals[late.source, default: []].formUnion(pages) }
            outcome = .failed(error.localizedDescription)
            saved = []
        }
        if !saved.isEmpty {
            do { heldUp = try await store.heldUpAudio(offered: late.offered, arrived: late.received, from: late.source) } catch {
                Self.syncLog.error("Could not read the missed pages: \(error.localizedDescription, privacy: .public)")
            }
        }
        if let record = late.record {
            history?.update(record) {
                $0.pagesCopied += saved.count { !late.saved.contains($0.index) }
                guard case .finished = $0.ending else { return }
                $0.ending = Self.ending(of: outcome)
                $0.heldUp = heldUp
            }
        }
        snapshot.pagesSavedLate += saved.count
        // The store was awaited, so the link can be gone, or another sync can have ended.
        guard isConnected(to: late.source), endedDownload?.clockStart == late.clockStart else { return }
        snapshot.heldUp = heldUp
        if case .finished = snapshot.sync { snapshot.sync = outcome }
    }

    /// Stops the watchdog, because a slow disk is not the pendant going quiet. Callers
    /// start it again if they still expect to hear from the pendant.
    private func savePages() async throws {
        guard let current = download, !current.unsaved.isEmpty else { return }
        download?.unsaved = []
        watchdog?.cancel()
        try await store.save(current.unsaved, from: current.source, finishedBefore: current.openPage)
        download?.savedSinceFreeing += current.unsaved.count
        guard let record = current.record else { return }
        let copied = current.unsaved.count { !current.saved.contains($0.index) }
        let freed = pagesFreed(since: current)
        history?.update(record) {
            $0.pagesCopied += copied
            $0.pagesFreed = max($0.pagesFreed, freed)
        }
    }

    /// How far the pendant's oldest page has moved since the download began. The pendant
    /// can take a while to report freed pages as gone, so this can lag behind.
    private func pagesFreed(since download: Download) -> Int {
        max(0, (snapshot.storage?.oldestPage ?? download.oldestPage) - download.oldestPage)
    }

    /// Once the pendant has answered both questions, it is still there although its pages stopped coming.
    private func endStoppedDownload() async {
        guard let current = download, !current.isCopied, let info = current.stop?.info, let storage = current.stop?.storage else { return }
        let source = PageStore.Source(deviceID: info.deviceID, storageInstance: info.storageInstance)
        if source == current.source, storage.oldestPage == current.oldestPage { download?.stoppedAt = current.nextPage }
        if current.received.isEmpty { await endDownload(current.outcome) } else { await finishDownload() }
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
        let question = ask()
        return FreeingRound(infoRequest: question.infoRequest, statusRequest: question.statusRequest, sent: sent)
    }

    /// The pendant answered both questions of the round. Checks that the last request did
    /// what was expected, then frees whatever the store can prove is saved.
    private func free(holding storage: PendantStatus.Storage) async {
        guard let round = freeing, let info = round.info else { return await endFreeing() }
        if let sent = round.sent {
            guard sent.fits(info, holding: storage) else {
                return await stopFreeing("its answer does not fit the request to free \(sent.proof.pages)")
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
        freeing = nil
        if let waiting = request {
            request = nil
            end(waiting, Self.ending(of: outcome))
        }
        guard let current = download else {
            snapshot.sync = outcome
            return
        }
        var outcome = outcome
        // A page that comes while the store is awaited must not start the download's ending again.
        download?.isCopied = true
        // Once its misses are noted, `saveLatePages` has to see to a page, or nothing says that it came.
        if !current.hasNotedMisses {
            do { try await savePages() } catch { outcome = .failed(error.localizedDescription) }
        }
        await noteMisses(after: outcome)
        // The store was awaited, so another caller may have ended this sync, and a new one can have begun.
        guard download?.clockStart == current.clockStart else { return }
        endedDownload = download
        download = nil
        if snapshot.link == .connected { send(.setTransferMode(.record)) }
        if case .finished = outcome { snapshot.lastSyncedAt = now() }
        snapshot.sync = outcome
        syncEnded(since: current.clockStart)
        if let record = current.record {
            let freed = pagesFreed(since: current), heldUp = snapshot.heldUp
            history?.update(record) {
                $0.pagesFreed = max($0.pagesFreed, freed)
                $0.endedAt = .now
                $0.ending = Self.ending(of: outcome)
                if case .finished = outcome { $0.heldUp = heldUp }
            }
        }
        // One can have come while the store was awaited.
        await saveLatePages()
    }

    /// Notes once for each download which pages it left behind, whatever ended it. Only one
    /// that ran to its end, with every message whole, says anything about those pages.
    private func noteMisses(after outcome: PendantSnapshot.Sync) async {
        guard let current = download, !current.hasNotedMisses else { return }
        download?.hasNotedMisses = true
        guard !current.needed.isEmpty else { return snapshot.heldUp = nil }
        let broken = undecodable + assembler.dropped + assembler.unfinished - current.droppedBefore
        if broken > 0 { Self.syncLog.notice("\(broken) messages of this download were incomplete or could not be decoded") }
        let isFinished = if case .finished = outcome { true } else { false }
        let lost = lostArrivals[current.source] ?? []
        do {
            snapshot.heldUp = try await store.noteMisses(of: DownloadReport(
                offered: current.offered, arrived: current.received, stoppedAt: current.stoppedAt,
                isConclusive: isFinished && broken == 0, lostArrivals: lost, arrivals: store.arrivalCount,
                connection: connection, endedAt: now()
            ), from: current.source)
            lostArrivals[current.source]?.subtract(lost)
        } catch {
            Self.syncLog.error("Could not note missed pages: \(error.localizedDescription, privacy: .public)")
            snapshot.heldUp = nil
        }
    }

    // MARK: - History

    /// Notes a sync that ended before any download began.
    private func end(_ waiting: Request, _ ending: SyncRecord.Ending) {
        syncEnded(since: waiting.clockStart)
        history?.add(SyncRecord(
            id: UUID(), startedAt: waiting.startedAt, trigger: waiting.trigger, inBackground: waiting.inBackground,
            endedAt: .now, ending: ending
        ))
    }

    private func syncEnded(since start: ContinuousClock.Instant) {
        let now = ContinuousClock.now
        lastSync = (now, now - start)
    }

    private static func ending(of outcome: PendantSnapshot.Sync) -> SyncRecord.Ending {
        switch outcome {
        case .finished(let summary): .finished(missingPages: summary.missingPages)
        case .failed(let message): .failed(message)
        // Only the person disconnecting ends a sync without a result.
        case .idle, .running: .stopped
        }
    }

    private func loseLink(isStillUp: Bool = false) async {
        let wasSyncing = download != nil || request != nil
        hasLink = hasLink && isStillUp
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
        } else if let download, download.hasStarted, download.nextPage != nil, download.stop == nil {
            let question = ask()
            self.download?.stop = Stop(infoRequest: question.infoRequest, statusRequest: question.statusRequest)
            restartWatchdog()
        } else if let download, !download.received.isEmpty {
            await finishDownload()
        } else if download == nil, let waiting = request,
                  let info = waiting.info ?? waiting.unnamedInfo, let storage = waiting.storage ?? waiting.unnamedStorage {
            // The pendant has had its time to name an answer. One that leaves the request
            // out of its answers is still copied from what it said since being asked.
            request?.info = info
            request?.storage = storage
            await beginDownloadIfPossible()
        } else {
            await endDownload(.failed("The pendant stopped responding. Try syncing again."))
        }
    }

    private func ask() -> Question {
        let asked = Question(infoRequest: send(.getDeviceInfo), statusRequest: send(.getDeviceStatus))
        question = asked
        return asked
    }

    /// Returns the request's ID, which the pendant repeats in its answer.
    @discardableResult private func send(_ command: PendantCommand) -> UInt64 {
        requestID += 1
        transport.send(command.encoded(messageIndex: messageIndex, requestID: requestID))
        messageIndex += 1
        return requestID
    }
}
