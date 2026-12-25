import Foundation

/// The transcripts this iPhone has fetched, so they can be read while the server is away.
public actor TranscriptCache {
    public struct Entry: Codable, Equatable, Sendable {
        public let serverID: String
        /// The last page of the recording the transcript was made from.
        public let lastPage: Int
        public let transcript: Transcript

        public init(serverID: String, lastPage: Int, transcript: Transcript) {
            self.serverID = serverID
            self.lastPage = lastPage
            self.transcript = transcript
        }
    }

    private let folder: URL

    public init(folder: URL) {
        self.folder = folder
    }

    /// Nil when there is none from this server, or it can't be read.
    public func entry(for key: RecordingKey, from serverID: String) -> Entry? {
        guard let data = try? Data(contentsOf: file(for: key)),
              let entry = try? JSONDecoder().decode(Entry.self, from: data), entry.serverID == serverID else { return nil }
        return entry
    }

    public func save(_ entry: Entry, for key: RecordingKey) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        // The server has them, so they needn't take up room in the iPhone's own backup.
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var folder = folder
        try folder.setResourceValues(values)
        // They are only shown on screen, so they can stay encrypted while the iPhone is locked.
        try JSONEncoder().encode(entry).write(to: file(for: key), options: [.atomic, .completeFileProtection])
    }

    public func removeAll() throws {
        do {
            try FileManager.default.removeItem(at: folder)
        } catch CocoaError.fileNoSuchFile {}
    }

    private func file(for key: RecordingKey) -> URL {
        folder.appending(path: "\(key.pendantId)-\(key.storageInstance)-\(key.firstPage).json")
    }
}
