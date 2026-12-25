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
        guard let data = try? Data(contentsOf: file(for: key, from: serverID)) else { return nil }
        return try? JSONDecoder().decode(Entry.self, from: data)
    }

    public func save(_ entry: Entry, for key: RecordingKey) throws {
        let file = file(for: key, from: entry.serverID)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        // The server has them, so they needn't take up room in the iPhone's own backup.
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var folder = folder
        try folder.setResourceValues(values)
        // They are only shown on screen, so they can stay encrypted while the iPhone is locked.
        try JSONEncoder().encode(entry).write(to: file, options: [.atomic, .completeFileProtection])
    }

    /// Removes every transcript but this server's, or all of them for nil.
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

    private func file(for key: RecordingKey, from serverID: String) -> URL {
        folder(for: serverID).appending(path: "\(key.pendantId)-\(key.storageInstance)-\(key.firstPage).json")
    }
}
