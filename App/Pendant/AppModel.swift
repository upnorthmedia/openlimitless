import Foundation
import Observation
import PendantKit
import PendantSimulator
import ServerKit
import UIKit

@MainActor @Observable
final class AppModel {
    private(set) var pendant = PendantSnapshot()
    private(set) var recordings: [Recording] = []
    /// Every sync the app has run, newest first.
    private(set) var syncs: [SyncRecord] = []
    /// Set when saved recordings cannot be read or written.
    private(set) var storageProblem: String?
    /// Nil when saved recordings cannot be opened.
    private(set) var backup: Backup?

    /// What iOS names when it starts the app again for its uploads.
    nonisolated static let uploadsIdentifier = "backup"

    private var store: PageStore?
    private var session: PendantSession?

    init(server: ServerConnection) {
        do {
            let pages = URL.applicationSupportDirectory.appending(path: "pages.sqlite")
            let store = try PageStore(url: pages)
            let history = SyncHistory(url: .applicationSupportDirectory.appending(path: "sync-history.json"))
            let session = PendantSession(
                transport: Self.makeTransport(), store: store, history: history, updatePacing: Self.updatePacing
            )
            self.store = store
            self.session = session
            syncs = history.records
            backup = Backup(
                pages: pages, ledger: .applicationSupportDirectory.appending(path: "backup.sqlite"), server: server,
                uploads: BackgroundUploads(
                    configuration: BackgroundUploads.configuration(identifier: Self.uploadsIdentifier),
                    folder: .applicationSupportDirectory.appending(path: "uploads")
                ),
                stayAwake: {
                    let time = ExtraTime()
                    return time.end
                }
            )
            Task { await session.run() }
            Task { [weak self] in
                for await snapshot in session.snapshots { await self?.update(snapshot) }
            }
            Task { [weak self] in
                for await records in history.changes { self?.syncs = records }
            }
            Task { await reloadRecordings() }
            // iOS can start the app with nobody looking, to hand back its link to the pendant.
            let inBackground = UIApplication.shared.applicationState == .background
            // Reconnect on launch, but leave the first Bluetooth permission prompt to a tap.
            let reconnects = BluetoothTransport.hasKnownPendant()
            Task {
                await session.setInBackground(inBackground)
                if reconnects { await session.connect() }
            }
        } catch {
            storageProblem = error.localizedDescription
        }
    }

    func connect() {
        Task { await session?.connect() }
    }

    func disconnect() {
        Task { await session?.disconnect() }
    }

    func syncNow() {
        Task { await session?.sync(.manual) }
    }

    func cameToTheFront() {
        Task {
            await session?.setInBackground(false)
            await session?.sync(.opened)
        }
    }

    func wentToTheBackground() {
        Task { await session?.setInBackground(true) }
    }

    func audioFile(for recording: Recording) async throws -> URL {
        guard let store else { throw CocoaError(.fileReadUnknown) }
        let packets = try await store.opusPackets(in: recording)
        return try await Self.writeAudio(packets)
    }

    @concurrent private static func writeAudio(_ packets: [Data]) async throws -> URL {
        let url = URL.temporaryDirectory.appending(path: "\(UUID().uuidString).caf")
        try OpusFile.write(packets, to: url)
        return url
    }

    #if targetEnvironment(simulator)
    /// With this launch argument the simulated pendant goes on recording and says so every
    /// few seconds, and the app syncs from those updates without the usual wait, so a UI
    /// test can watch one happen.
    private static let pendantKeepsRecording = ProcessInfo.processInfo.arguments.contains("-PendantKeepsRecording")
    #endif

    private static func makeTransport() -> any PendantTransport {
        #if targetEnvironment(simulator)
        let pendant = SimulatedPendant.demo()
        if pendantKeepsRecording { pendant.keepRecording(every: 4) }
        return pendant
        #else
        BluetoothTransport(restoreIdentifier: "pendant.central")
        #endif
    }

    private static var updatePacing: UpdatePacing {
        #if targetEnvironment(simulator)
        if pendantKeepsRecording { return UpdatePacing(minimumRest: .seconds(4), restPerSyncDuration: 0) }
        #endif
        return UpdatePacing()
    }

    private func update(_ snapshot: PendantSnapshot) async {
        let syncEnded = switch (pendant.sync, snapshot.sync) {
        case (let old, .finished), (let old, .failed): old != snapshot.sync
        default: false
        }
        pendant = snapshot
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
        } catch {
            storageProblem = error.localizedDescription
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
