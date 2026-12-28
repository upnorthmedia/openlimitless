import Foundation
import os

/// Uploads that iOS carries on with while the app is suspended, or after it was closed to free memory.
///
/// Such a session takes request bodies only from files, and iOS decides when it sends them, which
/// can be hours later. `Backup` uses it only while the app isn't in front.
public final class BackgroundUploads: Sendable {
    /// Kept with its task by iOS, so an answer still makes sense to a later launch of the app.
    struct Delivery: Codable, Sendable {
        let rows: IndexSet
        /// The pairing it was sent for.
        let deviceId: String
        let file: String
    }

    enum Event: Sendable {
        case answered(Delivery, Data, URLResponse)
        /// iOS has handed over everything that happened while the app was suspended.
        case finished
    }

    let events: AsyncStream<Event>
    private let session: URLSession
    private let folder: URL
    /// Held from writing a request's file until iOS has it, so that no listing of the folder falls between.
    private let handingOver = OSAllocatedUnfairLock()

    /// - Parameters:
    ///   - configuration: from `configuration(identifier:)`. There may be only one session with an identifier.
    ///   - folder: holds the requests on their way, and nothing else. Not in Caches: iOS may empty
    ///     that while the app is suspended, before it has sent them.
    public init(configuration: URLSessionConfiguration, folder: URL) {
        let (events, continuation) = AsyncStream<Event>.makeStream()
        self.events = events
        self.folder = folder
        session = URLSession(configuration: configuration, delegate: Answers(events: continuation, folder: folder), delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    public static func configuration(identifier: String) -> URLSessionConfiguration {
        let configuration = URLSessionConfiguration.background(withIdentifier: identifier)
        configuration.urlCache = nil
        configuration.httpCookieStorage = nil
        // What hasn't arrived by then is handed over again after the next sync, or sent when the app opens.
        configuration.timeoutIntervalForResource = 24 * 60 * 60
        return configuration
    }

    func deliveries() async -> [Delivery] {
        await session.allTasks.compactMap { Self.delivery(of: $0) }
    }

    func send(_ batch: BackupStore.Batch, with client: ServerClient, for deviceId: String) async throws {
        var request = try client.uploadRequest(batch.pages)
        let delivery = Delivery(rows: batch.rows, deviceId: deviceId, file: "\(UUID().uuidString).json")
        let file = folder.appending(path: delivery.file)
        try createFolder()
        let body = request.httpBody ?? Data()
        request.httpBody = nil
        let description = String(decoding: try JSONEncoder().encode(delivery), as: UTF8.self)
        try handingOver.withLock { [request] in
            try body.write(to: file)
            let task = session.uploadTask(with: request, fromFile: file)
            task.taskDescription = description
            task.resume()
        }
    }

    private func files() throws -> [URL] {
        try handingOver.withLock {
            do {
                return try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            } catch CocoaError.fileReadNoSuchFile {
                return []
            }
        }
    }

    private func createFolder() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        // These are copies of pages the phone keeps anyway, so its own backups leave them out.
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var folder = folder
        try folder.setResourceValues(values)
    }

    /// Stops these uploads and removes the pages written for them. Files that belong to no upload go too:
    /// a crash or a removal that failed can leave one behind, and nothing says which pages are in it.
    func cancel(where isUnwanted: @Sendable (Delivery) async throws -> Bool) async throws {
        // Listed before the uploads, so a file that is handed over meanwhile isn't taken for left behind.
        var unwanted = Set(try files().map(\.lastPathComponent))
        for task in await session.allTasks {
            guard let delivery = Self.delivery(of: task) else { continue }
            if try await isUnwanted(delivery) {
                task.cancel()
                unwanted.insert(delivery.file)
            } else {
                unwanted.remove(delivery.file)
            }
        }
        for file in unwanted {
            // A task that ends removes its own.
            do { try FileManager.default.removeItem(at: folder.appending(path: file)) } catch CocoaError.fileNoSuchFile {}
        }
        guard unwanted.isDisjoint(with: try files().map(\.lastPathComponent)) else { throw CocoaError(.fileWriteUnknown) }
    }

    func cancelAll() async {
        for task in await session.allTasks { task.cancel() }
        // Also removes what a crash left behind. One by one, because each cancelled task removes its
        // own file meanwhile, and removing the folder would stop at a file that is already gone.
        for file in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [] {
            try? FileManager.default.removeItem(at: file)
        }
    }

    fileprivate static func delivery(of task: URLSessionTask) -> Delivery? {
        try? JSONDecoder().decode(Delivery.self, from: Data((task.taskDescription ?? "").utf8))
    }
}

/// Collects each task's answer.
private final class Answers: NSObject, URLSessionDataDelegate {
    private let events: AsyncStream<BackgroundUploads.Event>.Continuation
    private let folder: URL
    private let received = OSAllocatedUnfairLock(initialState: [Int: Data]())

    init(events: AsyncStream<BackgroundUploads.Event>.Continuation, folder: URL) {
        self.events = events
        self.folder = folder
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        received.withLock { $0[dataTask.taskIdentifier, default: Data()].append(data) }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        let data = received.withLock { $0.removeValue(forKey: task.taskIdentifier) } ?? Data()
        guard let delivery = BackgroundUploads.delivery(of: task) else { return }
        try? FileManager.default.removeItem(at: folder.appending(path: delivery.file))
        // A background session follows redirects and never calls the delegate method that could refuse
        // them. iOS leaves the token out, but sends the pages along after a 307 or 308. So `Backup`
        // hands nothing over when the server's address has just answered it with a redirect, and an
        // answer from another address is told apart here: it isn't the server's.
        guard error == nil, let response = task.response, response.url == task.originalRequest?.url else { return }
        events.yield(.answered(delivery, data, response))
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        events.yield(.finished)
    }
}
