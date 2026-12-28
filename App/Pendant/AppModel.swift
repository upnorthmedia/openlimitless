import Foundation
import Observation
import os
import PendantKit
import PendantSimulator
import SampleRecordings
import ServerKit
import UIKit
#if targetEnvironment(simulator)
import notify
#endif

@MainActor @Observable
final class AppModel {
    private(set) var pendant = PendantSnapshot()
    private(set) var recordings: [Recording] = []
    /// False until the saved recordings have been read, when none may only mean not yet.
    private(set) var hasReadRecordings = false
    /// Every sync the app has run, newest first.
    private(set) var syncs: [SyncRecord] = []
    /// Set when saved recordings cannot be read or written.
    private(set) var storageProblem: String?
    /// The saved recordings are from a newer version of the app, and this one leaves them alone.
    private(set) var needsNewerApp = false
    /// Nil when saved recordings cannot be opened.
    private(set) var backup: Backup?
    /// Nil when saved recordings cannot be opened.
    private(set) var deletions: Deletions?
    /// What was deleted, which nothing on screen may show.
    var hidden: DeletedPages { deletions?.hidden ?? DeletedPages() }
    /// Nil on the simulator, which has no accessory setup, unless a test stands in for it, and for the
    /// samples, whose "Connect pendant" would otherwise set up the real one.
    let setup: PendantSetup?
    /// Whether to show what the pendant records, before the first one is connected.
    var isExplainingRecording = false
    /// Whether the person has read that and agreed, once for as long as the app is installed.
    private var agreedToRecord = UserDefaults.standard.bool(forKey: AppModel.agreedToRecordKey)
    private static let agreedToRecordKey = "AgreedToRecord"

    /// What iOS names when it starts the app again for its uploads.
    nonisolated static let uploadsIdentifier = "backup"

    /// The files made to play or share a recording. Those of a sample are deleted with it.
    let copies: TemporaryCopies
    /// Nil when this is the person's own recordings.
    private let samples: SampleRecordings?
    private var store: PageStore?
    private var session: PendantSession?
    private var following: [Task<Void, Never>] = []
    /// Those waiting for a sync to end, by what `startSync` gave them.
    private var syncWaiters: [(sync: Int, waiter: CheckedContinuation<Void, Never>)] = []
    private var isInFront = false

    /// The sample recordings, which know nothing of the person's own. Their pendant connects at once,
    /// and without a backup nothing can send them anywhere.
    init(samples: SampleRecordings) {
        self.samples = samples
        copies = TemporaryCopies(folder: samples.folder)
        setup = nil
        let session = PendantSession(transport: samples.pendant, store: samples.store, history: samples.history)
        store = samples.store
        followDeletions(Deletions(
            store: samples.store, server: samples.server, backup: nil, cache: samples.transcripts, copies: copies
        ))
        follow(session, samples.history)
        pendant.link = .searching
        Task { await session.connect() }
    }

    init(server: ServerConnection) {
        samples = nil
        copies = .app
        setup = Self.makeSetup()
        do {
            let pages = Self.folder.appending(path: "pages.sqlite")
            let store = try PageStore(url: pages)
            let history = SyncHistory(url: Self.folder.appending(path: "sync-history.json"))
            let session = PendantSession(
                transport: Self.makeTransport(), store: store, history: history, updatePacing: Self.updatePacing, now: Self.now
            )
            self.store = store
            let backup = Backup(
                pages: pages, ledger: Self.folder.appending(path: "backup.sqlite"), server: server,
                uploads: BackgroundUploads(
                    configuration: BackgroundUploads.configuration(identifier: Self.uploadsIdentifier),
                    folder: Self.folder.appending(path: "uploads")
                ),
                stayAwake: {
                    let time = ExtraTime()
                    return time.end
                }
            )
            self.backup = backup
            followDeletions(Deletions(store: store, server: server, backup: backup, cache: .app, copies: copies))
            follow(session, history)
            // Reconnect on launch, but leave the first Bluetooth permission prompt to a tap.
            let reconnects = hasPendant
            setup?.pendantRemoved = { [weak self] in self?.disconnect() }
            // True in a moment. Until then nobody has to connect anything.
            if reconnects { pendant.link = .searching }
            Task {
                // iOS can start the app with nobody looking, to hand back its link to the pendant. This
                // early `applicationState` says inactive either way, so only `cameToTheFront` tells.
                await session.setInBackground(!isInFront)
                guard reconnects else { return }
                if setup?.isDue == true {
                    // Setting the pendant up comes before connecting, and `setUpIfDue` does it. Started in
                    // the background, or locked, the app connects without.
                    try? await Task.sleep(for: .seconds(2))
                    guard let setup, setup.isDue, !maySetUp else { return }
                }
                await session.connect()
            }
        } catch {
            storageFailed(error)
        }
    }

    /// The screen says what to do, so the error's own words go to the log.
    private func storageFailed(_ error: any Error) {
        Logger(subsystem: "Pendant", category: "storage").error("\(error.localizedDescription, privacy: .public)")
        storageProblem = error.localizedDescription
        needsNewerApp = error as? StorageError == .newerApp
    }

    var isSample: Bool { samples != nil }

    /// Ends the samples and deletes them.
    func closeSamples() async {
        await session?.disconnect()
        for task in following { task.cancel() }
        samples?.close()
    }

    /// Call it before `follow`, which reads the recordings and must not show what is deleted.
    private func followDeletions(_ deletions: Deletions) {
        deletions.listChanged = { [weak self] in await self?.reloadRecordings() }
        self.deletions = deletions
    }

    private func follow(_ session: PendantSession, _ history: SyncHistory) {
        self.session = session
        syncs = history.records
        following = [
            Task { await session.run() },
            Task { [weak self] in
                for await snapshot in session.snapshots { await self?.update(snapshot) }
            },
            Task { [weak self] in
                for await records in history.changes { self?.syncs = records }
            },
            Task {
                await deletions?.look()
                // It has read them already if something is deleted.
                if !hasReadRecordings { await reloadRecordings() }
                await deletions?.tidy()
            },
        ]
    }

    func connect() {
        // Someone who connected a pendant before the app asked goes on as they did. The samples record
        // nobody, and agreeing there would count for the real pendant.
        guard isSample || agreedToRecord || hasPendant else {
            isExplainingRecording = true
            return
        }
        if let setup, !setup.hasPendant { return setUpPendant() }
        Task { await session?.connect() }
    }

    func agreeToRecord() {
        agreedToRecord = true
        UserDefaults.standard.set(true, forKey: Self.agreedToRecordKey)
    }

    func connectIfAgreed() {
        if agreedToRecord { connect() }
    }

    private var hasPendant: Bool { setup?.hasPendant ?? BluetoothTransport.hasKnownPendant() }

    private var maySetUp: Bool { isInFront && setup?.mayShowSheet() == true }

    /// Offers the setup once somebody can see the app: when it comes to the front, or after its lock was opened.
    /// - Returns: Whether there was something to set up. Connecting follows by itself then.
    @discardableResult
    func setUpIfDue() -> Bool {
        guard session != nil, isInFront, setup?.takeOffer() == true else { return false }
        setUpPendant()
        return true
    }

    /// Shows the system's sheet for the pendant, then connects.
    func setUpPendant() {
        guard let setup else { return }
        Task { await session?.connect(settingUp: setup) }
    }

    func disconnect() {
        Task { await session?.disconnect() }
    }

    func syncNow() {
        Task { await startSync() }
    }

    /// Starts a sync, or joins the one that runs.
    /// - Returns: What tells this sync from earlier ones, for `isOver`. Nil without a pendant to sync with.
    @discardableResult
    func startSync() async -> Int? { await session?.sync(.manual) }

    func isOver(_ sync: Int) -> Bool { pendant.syncsEnded > sync }

    /// Returns once the sync is over, or right away when there is no pendant to sync with.
    func syncUntilDone() async {
        guard let sync = await startSync(), !isOver(sync) else { return }
        await withCheckedContinuation { syncWaiters.append((sync, $0)) }
    }

    func cameToTheFront() {
        isInFront = true
        Task {
            await session?.setInBackground(false)
            if setUpIfDue() { return }
            await session?.sync(.opened)
            await setup?.forgetIfRemoved()
        }
        Task { await deletions?.tidy() }
    }

    func wentToTheBackground() {
        isInFront = false
        Task { await session?.setInBackground(true) }
    }

    func opusPackets(in recording: Recording) async throws -> [Data] {
        guard let store else { throw CocoaError(.fileReadUnknown) }
        return try await store.opusPackets(in: recording)
    }

    func openSound(of recording: Recording, _ open: (URL) throws -> Void) async throws {
        #if targetEnvironment(simulator)
        // With `-AudioWaits YES` the sound is ready once a UI test says so, so it can leave the app meanwhile.
        if UserDefaults.standard.bool(forKey: "AudioWaits") { try await Self.untilSoundIsReady() }
        #endif
        try await copies.sound(of: recording, packets: opusPackets, open: open)
    }

    #if targetEnvironment(simulator)
    private static func untilSoundIsReady() async throws {
        var token: Int32 = 0
        notify_register_check("com.upnorthmedia.wordfob.soundReady", &token)
        defer { notify_cancel(token) }
        var state: UInt64 = 0
        while state == 0 {
            try await Task.sleep(for: .milliseconds(100))
            notify_get_state(token, &state)
        }
    }

    /// With this launch argument the simulated pendant goes on recording and says so every
    /// few seconds, and the app syncs from those updates without the usual wait, so a UI
    /// test can watch one happen.
    private static let pendantKeepsRecording = ProcessInfo.processInfo.arguments.contains("-PendantKeepsRecording")
    /// `-PendantTrouble storageFull`, or another of these, for a pendant that needs somebody.
    /// Two at once are written `audioHeldUp,storageFull`.
    private enum Trouble: String {
        case storageFull, recordingOff, audioMissing, audioHeldUp, moreAudioHeldUp, audioStops, audioComesLate, audioUnreadable
        case pairingRefused, bluetoothOff, interrupted
    }
    /// `-SavedIn <name>` starts with nothing saved, and what is saved is there again at the next
    /// launch with the same name.
    private static let savedIn = UserDefaults.standard.string(forKey: "SavedIn").map { URL.temporaryDirectory.appending(path: $0) }
    #endif

    /// The time missed audio is noted at and shown by. `-Now 2026-03-14T10:00:00Z` stops it there for a UI test.
    nonisolated static let now: @Sendable () -> Date = {
        #if targetEnvironment(simulator)
        if let time = UserDefaults.standard.string(forKey: "Now").flatMap({ try? Date($0, strategy: .iso8601) }) { return { time } }
        #endif
        return { .now }
    }()

    /// Where everything the app saves is.
    static let folder: URL = {
        #if targetEnvironment(simulator)
        if let savedIn {
            try? FileManager.default.createDirectory(at: savedIn, withIntermediateDirectories: true)
            return savedIn
        }
        // For a UI test that needs the app as it is before anything was ever synced.
        if ProcessInfo.processInfo.arguments.contains("-NothingSaved") {
            let id = UserDefaults.standard.string(forKey: "EmptyStoreID").flatMap(UUID.init(uuidString:)) ?? UUID()
            let folder = URL.temporaryDirectory.appending(path: id.uuidString)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            return folder
        }
        // For a UI test of an app that can't open its saved recordings: a folder where the database goes.
        if ProcessInfo.processInfo.arguments.contains("-StorageBroken") {
            let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
            try? FileManager.default.createDirectory(at: folder.appending(path: "pages.sqlite"), withIntermediateDirectories: true)
            return folder
        }
        #endif
        return .applicationSupportDirectory
    }()

    private static func makeTransport() -> any PendantTransport {
        #if targetEnvironment(simulator)
        let troubles = (UserDefaults.standard.string(forKey: "PendantTrouble") ?? "")
            .split(separator: ",").compactMap { Trouble(rawValue: String($0)) }
        // The same recordings at every launch, as a real pendant's would be.
        let firstLaunch = try? savedIn?.resourceValues(forKeys: [.creationDateKey]).creationDate
        // Room for little more than the pages a pendant always keeps.
        let pendant = SimulatedPendant.demo(now: firstLaunch ?? .now, totalPages: troubles.contains(.storageFull) ? 11 : 95_232)
        var faults = SimulatedPendant.Faults()
        for trouble in troubles {
            switch trouble {
            case .recordingOff: faults.isRecordingOff = true
            case .audioMissing: faults.damagedPages = [110]
            case .audioHeldUp: faults.withheldPages = [110]
            case .moreAudioHeldUp: faults.withheldPages = [110, 130]
            case .audioStops: faults.stopsAtPage = 110
            case .audioComesLate: (faults.stopsAtPage, faults.sendsStoppedPage) = (110, .afterDownload)
            // An empty copy of a page counts only once it has come twice.
            case .audioUnreadable: pendant.setPages(pendant.storedPages.map { $0.index == 110 ? .init(index: 110, body: Data()) : $0 })
            case .pairingRefused: faults.linkProblem = .pairingRefused
            case .bluetoothOff: faults.linkProblem = .bluetoothOff
            case .interrupted: faults.isInterrupted = true
            case .storageFull: break
            }
        }
        pendant.setFaults(faults)
        if pendantKeepsRecording { pendant.keepRecording(every: 4) }
        return pendant
        #else
        BluetoothTransport(restoreIdentifier: "pendant.central")
        #endif
    }

    private static func makeSetup() -> PendantSetup? {
        #if targetEnvironment(simulator)
        ProcessInfo.processInfo.arguments.contains("-PendantSetupRefusedOnce") ? .demoRefusedOnce() : nil
        #else
        let isWorthMoving = if #available(iOS 26, *) { true } else { false }
        return PendantSetup(
            accessories: SystemAccessories(name: "Pendant", picture: UIImage(resource: .pendantSetup)),
            movesKnownPendant: isWorthMoving
        )
        #endif
    }

    private static var updatePacing: UpdatePacing {
        #if targetEnvironment(simulator)
        if pendantKeepsRecording { return UpdatePacing(minimumRest: .seconds(4), restPerSyncDuration: 0) }
        #endif
        return UpdatePacing()
    }

    private func update(_ snapshot: PendantSnapshot) async {
        var snapshot = snapshot
        // The link ends for the system's sheet and comes back after it, so nobody has to connect anything.
        if snapshot.link == .stopped, let setup, setup.isRunning, setup.hasPendant { snapshot.link = .searching }
        let hasNewPages = switch (pendant.sync, snapshot.sync) {
        case (let old, .finished), (let old, .failed): old != snapshot.sync || pendant.pagesSavedLate != snapshot.pagesSavedLate
        default: false
        }
        if snapshot.link == .connected, pendant.link != .connected { setup?.refresh() }
        pendant = snapshot
        for (sync, waiter) in syncWaiters where isOver(sync) { waiter.resume() }
        syncWaiters.removeAll { isOver($0.sync) }
        if hasNewPages {
            await reloadRecordings()
            backup?.start()
            // The pendant may have shown that it no longer has what was deleted.
            await deletions?.tidy()
        } else if case .running = snapshot.sync, case .backedUp = backup?.status(of: recordings) {
            // The first page this sync saves ends "Backed up", not the last.
            await backup?.refresh()
        }
    }

    private func reloadRecordings() async {
        do {
            let saved = try await store?.recordings() ?? []
            await backup?.refresh()
            recordings = saved
            hasReadRecordings = true
        } catch {
            storageFailed(error)
        }
    }
}

/// Time iOS gives the app to finish something after it leaves the screen, about 30 seconds.
@MainActor private final class ExtraTime {
    private var id = UIBackgroundTaskIdentifier.invalid

    init() {
        id = UIApplication.shared.beginBackgroundTask { [weak self] in self?.end() }
    }

    /// iOS closes an app that doesn't say it is done in time.
    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
