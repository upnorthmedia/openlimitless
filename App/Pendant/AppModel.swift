import Foundation
import Observation
import os
import PendantKit
import PendantSimulator
import SampleRecordings
import ServerKit
import UIKit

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
    /// Nil when saved recordings cannot be opened.
    private(set) var backup: Backup?
    /// Nil on the simulator, which has no accessory setup, unless a test stands in for it, and for the
    /// samples, whose "Connect pendant" would otherwise set up the real one.
    let setup: PendantSetup?

    /// What iOS names when it starts the app again for its uploads.
    nonisolated static let uploadsIdentifier = "backup"

    /// Nil when this is the person's own recordings.
    private let samples: SampleRecordings?
    private var store: PageStore?
    private var session: PendantSession?
    private var following: [Task<Void, Never>] = []
    /// Those waiting for the running sync to end.
    private var syncWaiters: [CheckedContinuation<Void, Never>] = []
    private var isInFront = false

    /// The sample recordings, which know nothing of the person's own. Their pendant connects at once,
    /// and without a backup nothing can send them anywhere.
    init(samples: SampleRecordings) {
        self.samples = samples
        setup = nil
        let session = PendantSession(transport: samples.pendant, store: samples.store, history: samples.history)
        store = samples.store
        follow(session, samples.history)
        pendant.link = .searching
        Task { await session.connect() }
    }

    init(server: ServerConnection) {
        samples = nil
        setup = Self.makeSetup()
        do {
            let pages = Self.folder.appending(path: "pages.sqlite")
            let store = try PageStore(url: pages)
            let history = SyncHistory(url: Self.folder.appending(path: "sync-history.json"))
            let session = PendantSession(
                transport: Self.makeTransport(), store: store, history: history, updatePacing: Self.updatePacing
            )
            self.store = store
            backup = Backup(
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
            follow(session, history)
            // Reconnect on launch, but leave the first Bluetooth permission prompt to a tap.
            let reconnects = setup?.hasPendant ?? BluetoothTransport.hasKnownPendant()
            setup?.pendantRemoved = { [weak self] in self?.disconnect() }
            // True in a moment. Until then nobody has to connect anything.
            if reconnects { pendant.link = .searching }
            Task {
                // iOS can start the app with nobody looking, to hand back its link to the pendant. This
                // early `applicationState` says inactive either way, so only `cameToTheFront` tells.
                await session.setInBackground(!isInFront)
                guard reconnects else { return }
                if setup?.isDue == true {
                    // Setting the pendant up comes before connecting, and `cameToTheFront` does it.
                    // Started in the background, the app never comes to the front, and connects.
                    try? await Task.sleep(for: .seconds(2))
                    if isInFront { return }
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
    }

    var isSample: Bool { samples != nil }

    /// Where files made to be shared go. Those of a sample are deleted with it.
    var sharedFolder: URL { samples?.folder ?? .shared }

    /// Ends the samples and deletes them.
    func closeSamples() async {
        await session?.disconnect()
        for task in following { task.cancel() }
        samples?.close()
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
            Task { await reloadRecordings() },
        ]
    }

    func connect() {
        if let setup, !setup.hasPendant { return setUpPendant() }
        Task { await session?.connect() }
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
        Task { await session?.sync(.manual) }
    }

    /// Returns once the sync is over, or right away when there is no pendant to sync with.
    func syncUntilDone() async {
        guard pendant.link == .connected else { return }
        await session?.sync(.manual)
        await withCheckedContinuation { syncWaiters.append($0) }
    }

    func cameToTheFront() {
        isInFront = true
        Task {
            await session?.setInBackground(false)
            if setup?.isDue == true { return setUpPendant() }
            await session?.sync(.opened)
            await setup?.forgetIfRemoved()
        }
    }

    func wentToTheBackground() {
        isInFront = false
        Task { await session?.setInBackground(true) }
    }

    func opusPackets(in recording: Recording) async throws -> [Data] {
        guard let store else { throw CocoaError(.fileReadUnknown) }
        return try await store.opusPackets(in: recording)
    }

    func audioFile(for recording: Recording) async throws -> URL {
        try await Self.writeAudio(opusPackets(in: recording), in: samples?.folder ?? .temporaryDirectory)
    }

    @concurrent private static func writeAudio(_ packets: [Data], in folder: URL) async throws -> URL {
        let url = folder.appending(path: "\(UUID().uuidString).caf")
        try OpusFile.write(packets, to: url)
        return url
    }

    #if targetEnvironment(simulator)
    /// With this launch argument the simulated pendant goes on recording and says so every
    /// few seconds, and the app syncs from those updates without the usual wait, so a UI
    /// test can watch one happen.
    private static let pendantKeepsRecording = ProcessInfo.processInfo.arguments.contains("-PendantKeepsRecording")
    /// `-PendantTrouble storageFull`, or another of these, for a pendant that needs somebody.
    private enum Trouble: String { case storageFull, recordingOff, audioMissing, pairingRefused, bluetoothOff, interrupted }
    #endif

    /// Where everything the app saves is.
    private static let folder: URL = {
        #if targetEnvironment(simulator)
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
        let trouble = UserDefaults.standard.string(forKey: "PendantTrouble").flatMap(Trouble.init)
        // Room for little more than the pages a pendant always keeps.
        let pendant = SimulatedPendant.demo(totalPages: trouble == .storageFull ? 11 : 95_232)
        var faults = SimulatedPendant.Faults()
        switch trouble {
        case .recordingOff: faults.isRecordingOff = true
        case .audioMissing: faults.damagedPages = [110]
        case .pairingRefused: faults.linkProblem = .pairingRefused
        case .bluetoothOff: faults.linkProblem = .bluetoothOff
        case .interrupted: faults.isInterrupted = true
        case .storageFull, nil: break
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
        let syncEnded = switch (pendant.sync, snapshot.sync) {
        case (let old, .finished), (let old, .failed): old != snapshot.sync
        default: false
        }
        if snapshot.link == .connected, pendant.link != .connected { setup?.refresh() }
        pendant = snapshot
        if case .running = snapshot.sync {} else {
            for waiter in syncWaiters { waiter.resume() }
            syncWaiters = []
        }
        if syncEnded {
            await reloadRecordings()
            backup?.start()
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
