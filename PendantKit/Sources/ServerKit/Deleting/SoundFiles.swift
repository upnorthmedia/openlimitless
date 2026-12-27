import Foundation
import PendantKit

/// The sound of recordings that were opened to be heard, in a temporary folder of their own.
public struct SoundFiles: Sendable {
    private let folder: URL

    public init(folder: URL = .temporaryDirectory.appending(path: "Sound")) {
        self.folder = folder
    }

    /// A new place for this recording's sound. Its name says which pages it is made from.
    public func newFile(for recording: Recording) throws -> URL {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let (source, pages) = (recording.source, recording.pages)
        let name = [source.deviceID, source.storageInstance, UInt64(pages.lowerBound), UInt64(pages.upperBound)].map(String.init)
        return folder.appending(path: name.joined(separator: "-") + "_\(UUID().uuidString).caf")
    }

    /// Removes the sound of deleted recordings, and anything whose name doesn't say what it is.
    func remove(_ deleted: DeletedPages) throws {
        for file in try files() where Self.isPart(of: deleted, file.lastPathComponent) { try FileManager.default.removeItem(at: file) }
    }

    /// Whatever is there when the app starts belongs to a recording that was open when it ended.
    public func removeAll() {
        try? FileManager.default.removeItem(at: folder)
        // Versions before this folder left theirs beside it.
        let beside = folder.deletingLastPathComponent()
        for file in (try? FileManager.default.contentsOfDirectory(at: beside, includingPropertiesForKeys: nil)) ?? []
        where file.pathExtension == "caf" { try? FileManager.default.removeItem(at: file) }
    }

    private func files() throws -> [URL] {
        do {
            return try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        } catch CocoaError.fileReadNoSuchFile {
            return []
        }
    }

    private static func isPart(of deleted: DeletedPages, _ name: String) -> Bool {
        let numbers = name.prefix { $0 != "_" }.split(separator: "-").compactMap { UInt64($0) }
        guard numbers.count == 4, numbers[2] <= numbers[3], let last = Int(exactly: numbers[3]) else { return true }
        return deleted.overlap(Int(numbers[2])...last, from: .init(deviceID: numbers[0], storageInstance: numbers[1]))
    }
}
