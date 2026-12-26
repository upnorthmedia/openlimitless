import Foundation
import PendantKit
import PendantSimulator
import ServerKit

/// Everything the app needs to show itself to somebody without a pendant and without a server: a
/// simulated pendant, a store for what it hands over, and answers from inside the app.
///
/// All of it is in one folder of its own that `close()` deletes. Nothing in here knows where real
/// recordings are, which pendant is real or which server the iPhone is paired with.
@MainActor
public final class SampleRecordings {
    /// Where the samples are while somebody looks at them. A file the app writes about them goes here too.
    public let folder: URL
    public let store: PageStore
    /// In memory, so that nothing writes to the folder once it is gone.
    public let history = SyncHistory(url: nil)
    public let pendant: any PendantTransport
    public let server: ServerConnection
    public let transcripts: TranscriptCache

    private let answers: SampleServer

    /// - Parameter parent: Holds nothing but samples.
    public init(
        in parent: URL = SampleRecordings.defaultParent, now: Date = .now, calendar: Calendar = .current
    ) async throws {
        Self.removeAll(in: parent)
        let content = try SampleContent.bundled()
        let timeline = try SampleTimeline(content, now: now, calendar: calendar)
        folder = parent.appending(path: UUID().uuidString)
        store = try PageStore(url: folder.appending(path: "pages.sqlite"))
        pendant = SimulatedPendant(pages: timeline.pages, pageInterval: 0.03, storageInstance: SampleTimeline.storageInstance)
        transcripts = TranscriptCache(folder: folder.appending(path: "transcripts"))
        answers = SampleServer(content, timeline, calendar: calendar)
        server = ServerConnection(storage: Memory(), deviceName: "iPhone", appVersion: "1", session: answers.session)
        try await server.pair(with: PairingLink(address: ServerAddress(answers.host), code: SampleServer.code))
    }

    /// Deletes every sample. The pendant has to be disconnected first.
    public func close() {
        answers.close()
        try? FileManager.default.removeItem(at: folder)
    }

    /// For samples left behind when the app was ended while somebody looked at them.
    public nonisolated static func removeAll(in parent: URL = SampleRecordings.defaultParent) {
        try? FileManager.default.removeItem(at: parent)
    }

    public nonisolated static var defaultParent: URL { .temporaryDirectory.appending(path: "Samples") }
}

/// Keeps the pairing with the bundled answers out of the Keychain, where the real one is.
private final class Memory: PairingStorage {
    func load() throws -> Data? { nil }
    func save(_ data: Data) throws {}
    func delete() throws {}
}
