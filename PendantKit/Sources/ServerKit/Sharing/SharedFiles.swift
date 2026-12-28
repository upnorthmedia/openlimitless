import Foundation
import PendantKit

/// Files made to be shared, in a temporary folder of their own that goes once they have been.
public struct SharedFiles: Identifiable, Sendable {
    /// Its folder, which no other share has.
    public var id: URL { folder }
    /// For each recording its sound, and after it its words if there are any.
    public internal(set) var urls: [URL] = []
    /// How many of the recordings are encrypted in part.
    public internal(set) var encrypted = 0
    /// How many go without their words, although there is a server to ask for them.
    public internal(set) var withoutWords = 0
    /// Why the server gave no words, when it could not be asked.
    public internal(set) var serverProblem: ServerError?

    private let folder: URL
    private let copies: TemporaryCopies

    @MainActor init(of recordings: [Recording], in copies: TemporaryCopies) throws {
        self.copies = copies
        folder = try copies.share(of: recordings)
    }

    /// Call it before the words are written. The server can have made them from more pages than this iPhone's
    /// recording has.
    @MainActor func addWords(of key: RecordingKey, through lastPage: Int) throws {
        try copies.add(key.pages(through: lastPage), from: key.source, to: folder)
    }

    /// Whether anybody may be offered these: they are still there, and nothing in them is deleted by now.
    @MainActor public func canBeShared(without deleted: DeletedPages) -> Bool { copies.isThere(folder, without: deleted) }

    @MainActor public func remove() { copies.remove(folder) }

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
