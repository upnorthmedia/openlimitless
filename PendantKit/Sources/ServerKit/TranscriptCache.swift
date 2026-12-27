import Foundation
import PendantKit

/// The transcripts this iPhone has fetched, and what was written about them, so they can be read while
/// the server is away.
public actor TranscriptCache {
    public struct Entry: Codable, Equatable, Sendable {
        public let serverID: String
        /// The last page of the recording the transcript was made from.
        public let lastPage: Int
        public let transcript: Transcript
        public let summary: Summary?
        public let corrections: Corrections?

        public init(
            serverID: String, lastPage: Int, transcript: Transcript, summary: Summary? = nil, corrections: Corrections? = nil
        ) {
            self.serverID = serverID
            self.lastPage = lastPage
            self.transcript = transcript
            self.summary = summary
            self.corrections = corrections
        }
    }

    private let folder: URL
    /// What is erased, or about to be. An answer that was on its way then must not bring its words back.
    private var keptOut = DeletedPages()

    public init(folder: URL) {
        self.folder = folder
    }

    /// Nil when there is none from this server, or it can't be read.
    public func entry(for key: RecordingKey, from serverID: String) -> Entry? {
        read(file(for: key, from: serverID))
    }

    public func save(_ entry: Entry, for key: RecordingKey) throws {
        guard !keptOut.overlap(key.firstPage...max(key.firstPage, entry.lastPage), from: key.source) else { return }
        try write(entry, to: file(for: key, from: entry.serverID))
    }

    /// The titles and recaps last seen on this server. Nil when there are none, or they can't be read.
    func overview(from serverID: String) -> RecordingSummaries.Overview? {
        read(overviewFile(from: serverID))
    }

    func save(_ overview: RecordingSummaries.Overview, from serverID: String) throws {
        try write(overview.without(keptOut), to: overviewFile(from: serverID))
    }

    /// Saves nothing more that is made from these pages.
    func keepOut(_ deleted: DeletedPages) { keptOut = deleted }

    /// Erases every transcript, title and recap that is made from these pages, whichever server it is
    /// from, and looks whether they are gone. Throws when a file can't be read or removed now.
    func erase(_ deleted: DeletedPages) throws {
        guard !deleted.isEmpty else { return }
        for file in try files() where try holds(file, any: deleted) {
            if file.lastPathComponent == Self.overviewName, let overview: RecordingSummaries.Overview = read(file) {
                try write(overview.without(deleted), to: file)
            } else {
                try FileManager.default.removeItem(at: file)
            }
        }
        for file in try files() where try holds(file, any: deleted) { throw CocoaError(.fileWriteUnknown) }
    }

    /// Whether a file has words from these pages, or is damaged, which counts as if it had. Throws while
    /// the iPhone is locked, when none can be read.
    private func holds(_ file: URL, any deleted: DeletedPages) throws -> Bool {
        if file.lastPathComponent == Self.overviewName {
            let saved = try Data(contentsOf: file)
            guard let overview = try? JSONDecoder().decode(RecordingSummaries.Overview.self, from: saved) else { return true }
            return overview.without(deleted) != overview
        }
        let numbers = file.deletingPathExtension().lastPathComponent.split(separator: "-").compactMap { UInt64($0) }
        guard numbers.count == 3, let first = Int(exactly: numbers[2]) else { return false }
        let source = PageStore.Source(deviceID: numbers[0], storageInstance: numbers[1])
        guard let ranges = deleted.ranges[source], ranges.contains(where: { $0.upperBound >= first }) else { return false }
        let saved = try Data(contentsOf: file)
        guard let entry = try? JSONDecoder().decode(Entry.self, from: saved) else { return true }
        return deleted.overlap(first...max(first, entry.lastPage), from: source)
    }

    private func files() throws -> [URL] {
        do {
            return try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil).flatMap {
                try FileManager.default.contentsOfDirectory(at: $0, includingPropertiesForKeys: nil)
            }
        } catch CocoaError.fileReadNoSuchFile {
            return []
        }
    }

    /// Puts somebody's new name in every saved transcript, or takes the old one out for nil.
    func replace(_ person: Person.ID, with new: Person?, from serverID: String) {
        let folder = folder(for: serverID)
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] {
            let file = folder.appending(path: name)
            // The overview isn't an entry, so it can't be read as one.
            guard let entry: Entry = read(file), entry.transcript.speakers?.contains(where: { $0.person?.id == person }) == true
            else { continue }
            // One that can't be written keeps the old name until the server is asked again.
            try? write(Entry(
                serverID: entry.serverID, lastPage: entry.lastPage,
                transcript: entry.transcript.replacing(person, with: new), summary: entry.summary, corrections: entry.corrections
            ), to: file)
        }
    }

    private func read<Saved: Decodable>(_ file: URL) -> Saved? {
        guard let data = try? Data(contentsOf: file) else { return nil }
        return try? JSONDecoder().decode(Saved.self, from: data)
    }

    private func write(_ saved: some Encodable, to file: URL) throws {
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        // The server has them, so they needn't take up room in the iPhone's own backup.
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var folder = folder
        try folder.setResourceValues(values)
        // They are only shown on screen, so they can stay encrypted while the iPhone is locked.
        try JSONEncoder().encode(saved).write(to: file, options: [.atomic, .completeFileProtection])
    }

    /// Removes everything but this server's, or all of it for nil.
    public func removeAll(except serverID: String?) throws {
        let kept = serverID.map { folder(for: $0).lastPathComponent }
        do {
            for name in try FileManager.default.contentsOfDirectory(atPath: folder.path) where name != kept {
                try FileManager.default.removeItem(at: folder.appending(path: name))
            }
        } catch CocoaError.fileReadNoSuchFile {}
    }

    private func folder(for serverID: String) -> URL {
        // The server chose its ID, so nothing in it may lead out of the folder.
        folder.appending(path: "server-" + serverID.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!)
    }

    private func overviewFile(from serverID: String) -> URL { folder(for: serverID).appending(path: Self.overviewName) }

    private static let overviewName = "overview.json"

    private func file(for key: RecordingKey, from serverID: String) -> URL {
        folder(for: serverID).appending(path: "\(key.pendantId)-\(key.storageInstance)-\(key.firstPage).json")
    }
}
