import Foundation
import PendantKit

/// Files made to be shared, in a temporary folder of their own that goes once they have been.
public struct SharedFiles: Identifiable, Sendable {
    public let id = UUID()
    /// For each recording its sound, and after it its words if there are any.
    public internal(set) var urls: [URL] = []
    /// How many of the recordings are encrypted in part.
    public internal(set) var encrypted = 0
    /// How many go without their words, although there is a server to ask for them.
    public internal(set) var withoutWords = 0
    /// Why the server gave no words, when it could not be asked.
    public internal(set) var serverProblem: ServerError?

    private let recordings: [Recording]
    private let folder: URL

    init(of recordings: [Recording], in root: URL) throws {
        self.recordings = recordings
        folder = root.appending(path: id.uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    /// Whether one of the recordings is deleted by now, so that nobody may be offered these.
    public func hasDeleted(_ deleted: DeletedPages) -> Bool {
        recordings.contains { deleted.overlap($0.pages, from: $0.source) }
    }

    public func remove() {
        try? FileManager.default.removeItem(at: folder)
    }

    /// Whatever is still there when the app starts belongs to a share the app did not live to end.
    public static func removeAll(in root: URL = .shared) {
        try? FileManager.default.removeItem(at: root)
    }

    /// Named after when it was recorded, as in the server's export.
    func url(for recording: Recording, timeZone: TimeZone) -> URL {
        let name = recording.startedAt?.written("yyyy-MM-dd_HH-mm-ss", in: timeZone) ?? "recording-\(recording.pages.lowerBound)"
        let taken = Set(urls.map { $0.deletingPathExtension().lastPathComponent })
        var free = name, number = 1
        while taken.contains(free) {
            number += 1
            free = "\(name)-\(number)"
        }
        return folder.appending(path: free)
    }
}

extension URL {
    public static let shared = temporaryDirectory.appending(path: "Shared")
}
