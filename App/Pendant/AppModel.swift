import Foundation
import Observation
import PendantKit
import PendantSimulator

@MainActor @Observable
final class AppModel {
    private(set) var pendant = PendantSnapshot()
    private(set) var recordings: [Recording] = []
    /// Set when saved recordings cannot be read or written.
    private(set) var storageProblem: String?

    private var store: PageStore?
    private var session: PendantSession?

    init() {
        do {
            let store = try PageStore(url: .applicationSupportDirectory.appending(path: "pages.sqlite"))
            let session = PendantSession(transport: Self.makeTransport(), store: store)
            self.store = store
            self.session = session
            Task { await session.run() }
            Task { [weak self] in
                for await snapshot in session.snapshots { await self?.update(snapshot) }
            }
            Task { await reloadRecordings() }
            // Reconnect on launch, but leave the first Bluetooth permission prompt to a tap.
            if BluetoothTransport.hasKnownPendant() { connect() }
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

    func syncIfConnected() {
        Task { await session?.sync() }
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

    private static func makeTransport() -> any PendantTransport {
        #if targetEnvironment(simulator)
        SimulatedPendant.demo()
        #else
        BluetoothTransport(restoreIdentifier: "pendant.central")
        #endif
    }

    private func update(_ snapshot: PendantSnapshot) async {
        let syncEnded = switch (pendant.sync, snapshot.sync) {
        case (let old, .finished), (let old, .failed): old != snapshot.sync
        default: false
        }
        pendant = snapshot
        if syncEnded { await reloadRecordings() }
    }

    private func reloadRecordings() async {
        do {
            recordings = try await store?.recordings() ?? []
        } catch {
            storageProblem = error.localizedDescription
        }
    }
}
