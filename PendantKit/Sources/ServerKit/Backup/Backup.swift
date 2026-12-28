import Foundation
import Network
import Observation
import os
import PendantKit

/// Uploads every saved page to the paired server, by itself, and says how far it is.
///
/// It only ever reads the saved pages. Nothing here decides what a pendant frees or what the phone
/// keeps. A page counts as backed up when the server has answered that it holds the same bytes.
@MainActor @Observable
public final class Backup {
    /// How the app keeps the phone from suspending it for a moment. Returns how to stop that.
    public typealias StayingAwake = @MainActor () -> @MainActor () -> Void

    /// A run that has something to do and a server that answered.
    private struct Work {
        /// Everything there was to do since it began.
        var places: PageSet
        let confirmedBefore: Int
    }

    /// While the app is in front it uploads by itself, which starts at once. Otherwise it hands its
    /// uploads to iOS, which goes on while the app is suspended.
    public var isInForeground = false {
        didSet { if isInForeground != oldValue { start() } }
    }

    private(set) var snapshot: BackupStore.Snapshot?
    private var problem: BackupProblem?
    private var isOnline = true
    private var work: Work?
    /// The pages in the request that is out now.
    private var sending = PageSet()

    @ObservationIgnored private(set) var run: Task<Void, Never>?
    @ObservationIgnored private(set) var retry: Task<Void, Never>?
    @ObservationIgnored private var isWanted = false
    @ObservationIgnored private var failures = 0
    /// The device id of the last pairing that was tried.
    @ObservationIgnored private var triedAs: String?
    @ObservationIgnored private var backgroundUploadsHelped = false
    /// iOS can be done before anyone asks, so this is kept until someone does.
    @ObservationIgnored private var eventsAreFinished = false
    /// Tells the server what was deleted here and hears what was deleted elsewhere. It comes before the
    /// pages, so that none of a deleted recording is asked about or sent.
    @ObservationIgnored var agreeOnDeletions: ((ServerConnection.Pairing) async throws -> Void)?
    /// Whether the server still has to hear of a deletion, which is worth trying again for.
    @ObservationIgnored var hasDeletionsToSend = false
    @ObservationIgnored private var waitingForEvents: [CheckedContinuation<Void, Never>] = []
    /// The last that touched what iOS is given to send.
    @ObservationIgnored private var changingUploads: Task<Void, Never>?
    /// Runs between reading pages and giving them to iOS, where a test deletes them.
    @ObservationIgnored var hasReadBatch: @MainActor () async -> Void = {}

    private let server: ServerConnection
    private let store: BackupStore
    let uploads: BackgroundUploads?
    private let firstRetry: Duration
    private let stayAwake: StayingAwake
    private static let log = Logger(subsystem: "ServerKit", category: "backup")

    private static let longestRetry = Duration.seconds(300)
    /// About 20 MB of files. iOS starts the app again once they are sent, and it hands over more.
    private static let batchesInBackground = 24

    /// - Parameters:
    ///   - pages: the database `PageStore` keeps. It has to exist before the first `start`.
    ///   - ledger: this backup's own file, for what the server confirmed.
    ///   - network: whether the phone has a network, each time that changes.
    ///   - firstRetry: how long to wait after a first failure. Each further one doubles it.
    public init(
        pages: URL, ledger: URL, server: ServerConnection, uploads: BackgroundUploads?,
        network: AsyncStream<Bool> = Backup.networkChanges(), firstRetry: Duration = .seconds(5),
        stayAwake: @escaping StayingAwake = { {} }
    ) {
        store = BackupStore(pages: pages, ledger: ledger)
        self.server = server
        self.uploads = uploads
        self.firstRetry = firstRetry
        self.stayAwake = stayAwake
        Task { [weak self] in
            for await isOnline in network { self?.networkChanged(isOnline) }
        }
        if let events = uploads?.events {
            Task { [weak self] in
                for await event in events { await self?.receive(event) }
            }
        }
    }

    public nonisolated static func networkChanges() -> AsyncStream<Bool> {
        let (changes, continuation) = AsyncStream<Bool>.makeStream()
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { continuation.yield($0.status == .satisfied) }
        continuation.onTermination = { _ in monitor.cancel() }
        monitor.start(queue: DispatchQueue(label: "backup.network"))
        return changes
    }

    // MARK: - What to show

    /// Nil when there is nothing to say: no server is set up, or no page is saved yet.
    /// - Parameter recordings: all that are saved on this phone.
    public func status(of recordings: [Recording]) -> BackupStatus? {
        guard let pairing = knownPairing else { return nil }
        guard let snapshot, isHolder(of: snapshot, pairing) else {
            return problem == .storage ? .waiting(recordings: recordings.count, for: .storage) : nil
        }
        if snapshot.pending.isEmpty { return snapshot.confirmedAt.map { .backedUp(at: $0) } }
        let waiting = recordings.count { snapshot.pending.overlaps($0) }
        if let work = shownWork {
            let total = recordings.count { work.places.overlaps($0) }
            let confirmed = max(0, snapshot.confirmedRows - work.confirmedBefore)
            return .backingUp(
                done: total - waiting, total: total, progress: Double(confirmed) / Double(confirmed + snapshot.pendingRows)
            )
        }
        if problem == .server(.notReachable) {
            return isOnline ? .serverNotReachable(recordings: waiting) : .waiting(recordings: waiting, for: .offline)
        }
        return .waiting(recordings: waiting, for: problem)
    }

    /// When the server last confirmed a page. Others can still wait then.
    public var confirmedAt: Date? {
        guard let pairing = knownPairing, let snapshot, isHolder(of: snapshot, pairing) else { return nil }
        return snapshot.confirmedAt
    }

    /// Nil when no server is set up.
    public func state(of recording: Recording) -> RecordingBackup? {
        guard let pairing = knownPairing, let snapshot, isHolder(of: snapshot, pairing) else { return nil }
        if !snapshot.pending.overlaps(recording) { return .backedUp }
        return shownWork != nil && sending.overlaps(recording) ? .backingUp : .waiting
    }

    /// The run to show as backing up. A try that follows a failure shows once the server has confirmed
    /// something. Shown any sooner, each try that fails would swap the failure for "Backing up" and back,
    /// which moves what is under it on the screen and can take away a tap.
    private var shownWork: Work? {
        guard let work, let snapshot, problem == nil || snapshot.confirmedRows > work.confirmedBefore else { return nil }
        return work
    }

    /// The server this phone is paired with, or was until the server stopped accepting it.
    private var knownPairing: ServerConnection.Pairing? {
        switch server.state {
        case .paired(let pairing), .refused(let pairing): pairing
        case .notPaired, .unreadable: nil
        }
    }

    /// Whether what is known was confirmed by this server. A restore is noticed when it answers.
    private func isHolder(of snapshot: BackupStore.Snapshot, _ pairing: ServerConnection.Pairing) -> Bool {
        snapshot.holder?.serverId == pairing.server.id && snapshot.holder?.ownerId == pairing.owner.id
    }

    // MARK: - When to run

    /// Backs up what isn't yet. Call it when there may be something new, or a failed try may work now.
    /// - Returns: what ends when there is nothing left to do, or nothing more can be done now.
    @discardableResult
    public func start() -> Task<Void, Never> {
        failures = 0
        return startRun()
    }

    /// Looks again at what is saved. Call it before showing new recordings, or they would count as
    /// backed up until the next run.
    public func refresh() async {
        guard let pairing = knownPairing else { return }
        do {
            try await adoptIfNew(pairing)
            snapshot = try await store.snapshot()
        } catch {
            fail(with: error)
        }
    }

    /// Returns once iOS has handed over the answers it collected, they are written down and what is
    /// left is on its way. Returns early when cancelled, which is how iOS says that time is up.
    public func finishBackgroundUploads() async {
        await withTaskCancellationHandler {
            await withCheckedContinuation {
                if eventsAreFinished || Task.isCancelled { $0.resume() } else { waitingForEvents.append($0) }
            }
            eventsAreFinished = false
            await run?.value
        } onCancel: {
            Task { @MainActor in
                stopWaitingForEvents()
                if !isInForeground { run?.cancel() }
            }
        }
    }

    private func stopWaitingForEvents() {
        for waiting in waitingForEvents { waiting.resume() }
        waitingForEvents = []
    }

    @discardableResult
    private func startRun() -> Task<Void, Never> {
        retry?.cancel()
        retry = nil
        isWanted = true
        if let run { return run }
        let run = Task {
            let stopStayingAwake = stayAwake()
            while isWanted {
                isWanted = false
                await runOnce()
            }
            self.run = nil
            stopStayingAwake()
        }
        self.run = run
        return run
    }

    private func networkChanged(_ isOnline: Bool) {
        // A try without a network says nothing about how the next one will go.
        if isOnline, !self.isOnline, problem == .server(.notReachable) { problem = nil }
        self.isOnline = isOnline
        if isOnline { start() }
    }

    private func runOnce() async {
        do {
            let hasEverything = try await backUp()
            // Not after each answer: a server that keeps changing its mind answers some requests well,
            // and would be asked again without a pause for as long as it does.
            failures = hasDeletionsToSend ? failures + 1 : 0
            problem = hasEverything ? nil : .refusedPages
            if hasDeletionsToSend { retryLater() }
        } catch {
            fail(with: error)
        }
        work = nil
        sending = PageSet()
    }

    private func fail(with error: any Error) {
        switch error {
        case is BackupStore.OtherHolder:
            isWanted = true
        case is BackupStore.ServerRestored:
            // Tried again at once, unless the server keeps changing its mind.
            failures += 1
            if failures == 1 { isWanted = true } else { retryLater() }
        case ServerError.notPaired:
            problem = nil
        case ServerError.deviceRefused:
            problem = .server(.deviceRefused)
        case let error as ServerError:
            problem = .server(error)
            failures += 1
            retryLater()
        case is CancellationError:
            failures += 1
            retryLater()
        default:
            Self.log.error("Backup stopped: \(String(describing: error), privacy: .public)")
            problem = .storage
            failures += 1
            retryLater()
        }
    }

    /// Only while the app is in front. Otherwise it is about to be suspended, and tries again after
    /// the next sync or when it is opened.
    private func retryLater() {
        guard isInForeground, snapshot?.pending.isEmpty != true || hasDeletionsToSend else { return }
        let delay = min(firstRetry * (1 << min(failures - 1, 10)), Self.longestRetry)
        retry?.cancel()
        retry = Task { [weak self] in
            try? await Task.sleep(for: delay)
            if !Task.isCancelled { self?.startRun() }
        }
    }

    // MARK: - Backing up

    /// - Returns: false when the server refused some pages and has everything else.
    private func backUp() async throws -> Bool {
        guard let pairing = try await signIn() else { return true }
        try await agreeOnDeletions?(pairing)
        try await look()
        if isInForeground {
            await uploads?.cancelAll()
            for question in try await store.deletedPages() { try await ask(question, as: pairing) }
            for page in try await store.refusedPages() { try await send(page, as: pairing) }
        }
        while true {
            if let question = try await store.nextQuestion() {
                begin()
                try await ask(question, as: pairing)
            } else if !isInForeground {
                try await handOver(as: pairing)
                return true
            } else if let batch = try await store.nextBatch() {
                try await send(batch, as: pairing)
            } else {
                break
            }
            try await look()
        }
        try await look()
        return snapshot?.pending.isEmpty ?? true
    }

    /// Asks the server whether it still accepts this phone and whether it was restored.
    /// - Returns: nil when there is no server.
    private func signIn() async throws -> ServerConnection.Pairing? {
        if let pairing = knownPairing {
            // What stopped an earlier pairing says nothing about this one.
            if pairing.device.id != triedAs { (triedAs, problem) = (pairing.device.id, nil) }
            try await adoptIfNew(pairing)
            try await look()
        }
        await server.check()
        try Task.checkCancellation()
        switch server.state {
        case .paired(let pairing):
            if case .failed(let error) = server.reach {
                // iOS can wait for the server to be reachable. The app is suspended before it can.
                if error == .notReachable, !isInForeground { try await handOver(as: pairing) }
                throw error
            }
            try await store.adopt(Self.holder(pairing))
            try await look()
            return pairing
        case .refused:
            await uploads?.cancelAll()
            throw ServerError.deviceRefused
        case .notPaired:
            await uploads?.cancelAll()
            return nil
        case .unreadable:
            return nil
        }
    }

    private func ask(_ question: BackupStore.Question, as pairing: ServerConnection.Pairing) async throws {
        let answer = try await server.perform { try await $0.checkPages(question.keys) }
        try await store.record(answer, to: question, from: Self.holder(pairing))
    }

    private func send(_ batch: BackupStore.Batch, as pairing: ServerConnection.Pairing) async throws {
        begin()
        sending = batch.places
        let answer = try await server.perform { try await $0.uploadPages(batch.pages) }
        try await store.record(answer, to: batch.rows, from: Self.holder(pairing))
    }

    private func begin() {
        guard work == nil, let snapshot else { return }
        work = Work(places: snapshot.pending, confirmedBefore: snapshot.confirmedRows)
    }

    /// Follows what is left to do.
    private func look() async throws {
        let now = try await store.snapshot()
        work?.places.formUnion(now.pending)
        snapshot = now
    }

    /// A newly paired server has confirmed nothing, whatever the one before it did.
    private func adoptIfNew(_ pairing: ServerConnection.Pairing) async throws {
        let known = try await store.snapshot()
        if !isHolder(of: known, pairing) { try await store.adopt(Self.holder(pairing)) }
    }

    private static func holder(_ pairing: ServerConnection.Pairing) -> BackupLedger.Holder {
        .init(serverId: pairing.server.id, ownerId: pairing.owner.id, restoreId: pairing.server.restoreId)
    }

    /// Stops what iOS was given to send of a recording that has been deleted since. After it, nothing that was
    /// read before the deletion can still be given to iOS.
    func stopUploadsOfDeletedPages() async throws {
        try await changeUploads { [uploads, store] in
            try await uploads?.cancel { try await store.hasDeleted($0.rows) }
        }
    }

    /// One after the other. Pages that were read before a deletion could otherwise be written for iOS after
    /// the deletion had looked for them.
    private func changeUploads<Result: Sendable>(_ change: @escaping @MainActor () async throws -> Result) async throws -> Result {
        let before = changingUploads
        let changing = Task {
            await before?.value
            return try await change()
        }
        changingUploads = Task { _ = await changing.result }
        return try await changing.value
    }

    // MARK: - While the app isn't in front

    private func handOver(as pairing: ServerConnection.Pairing) async throws {
        guard let uploads, let client = server.client else { return }
        let deliveries = await uploads.deliveries()
        var rows = deliveries.reduce(into: IndexSet()) { $0.formUnion($1.rows) }
        for _ in deliveries.count..<max(deliveries.count, Self.batchesInBackground) {
            let handedOver = try await changeUploads { [store, rows] () -> IndexSet? in
                guard let batch = try await store.nextBatch(skipping: rows) else { return nil }
                await self.hasReadBatch()
                try await uploads.send(batch, with: client, for: pairing.device.id)
                return batch.rows
            }
            guard let handedOver else { return }
            rows.formUnion(handedOver)
        }
    }

    func receive(_ event: BackgroundUploads.Event) async {
        switch event {
        case .answered(let delivery, let data, let response):
            guard case .paired(let pairing) = server.state, pairing.device.id == delivery.deviceId else { return }
            do {
                let answer: PagesUploadAnswer = try await server.perform { try $0.answer(data, response) }
                if try await store.record(answer, to: delivery.rows, from: Self.holder(pairing)) { backgroundUploadsHelped = true }
                snapshot = try await store.snapshot()
                // It may disagree with what is known, and the last run may have ended before it came.
                if isInForeground { startRun() }
            } catch is BackupStore.ServerRestored {
                start()
            } catch {
                // Nothing was confirmed, so these pages are sent again.
                Self.log.error("An upload in the background failed: \(String(describing: error), privacy: .public)")
            }
        case .finished:
            // Hands over the rest, but only if that works: the server may be refusing everything.
            if backgroundUploadsHelped, !isInForeground { start() }
            backgroundUploadsHelped = false
            eventsAreFinished = waitingForEvents.isEmpty
            stopWaitingForEvents()
        }
    }
}
