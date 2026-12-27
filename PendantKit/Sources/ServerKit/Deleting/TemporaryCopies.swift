import Foundation
import os
import PendantKit

/// The temporary files that hold somebody's sound or words: a recording that is open, and what is being shared.
///
/// Whoever makes one removes it when done with it, also when making it fails. Until then no deletion of what
/// is in it counts as erased.
@MainActor
public final class TemporaryCopies {
    public static let app = TemporaryCopies(folder: .temporaryDirectory)

    /// A recording that is erased, or about to be, may not be copied any more.
    public struct Erased: Error {}
    /// Something still uses a copy of what is due to be erased.
    struct InUse: Error {}

    private struct Copy {
        var parts: [(pages: ClosedRange<Int>, source: PageStore.Source)]
        var isInUse = true

        func has(_ deleted: DeletedPages) -> Bool { parts.contains { deleted.overlap($0.pages, from: $0.source) } }
    }

    /// Runs when something that erasing waited for is gone.
    var isGone: @MainActor () async -> Void = {}

    /// By file name, which is different for each.
    private var copies: [String: Copy] = [:]
    private var keptOut = DeletedPages()
    private var erasingWaits = false
    private let folder: URL
    private var folders: [URL] { [folder.appending(path: "Sound"), folder.appending(path: "Shared")] }
    private static let log = Logger(subsystem: "ServerKit", category: "deleting")

    public init(folder: URL) {
        self.folder = folder
    }

    /// Writes a recording's sound to a file, and opens that. Whoever opened it removes it.
    ///
    /// - Parameters:
    ///   - packets: reads the sound.
    ///   - open: the file is gone again when this throws.
    public func sound<Opened>(
        of recording: Recording, packets: (Recording) async throws -> [Data], open: (URL) throws -> Opened
    ) async throws -> Opened {
        let file = folders[0].appending(path: "\(UUID().uuidString).caf")
        try add(recording.pages, from: recording.source, to: file)
        do {
            try FileManager.default.createDirectory(at: folders[0], withIntermediateDirectories: true)
            try await Self.write(try await packets(recording), to: file)
            return try open(file)
        } catch {
            remove(file)
            throw error
        }
    }

    @concurrent private static func write(_ packets: [Data], to file: URL) async throws {
        try OpusFile.write(packets, to: file)
    }

    /// A new folder for files made from these recordings.
    func share(of recordings: [Recording]) throws -> URL {
        let share = folders[1].appending(path: UUID().uuidString)
        do {
            for recording in recordings { try add(recording.pages, from: recording.source, to: share) }
            try FileManager.default.createDirectory(at: share, withIntermediateDirectories: true)
            return share
        } catch {
            remove(share)
            throw error
        }
    }

    /// Call it before anything made from these pages is written.
    func add(_ pages: ClosedRange<Int>, from source: PageStore.Source, to copy: URL) throws {
        guard !keptOut.overlap(pages, from: source) else { throw Erased() }
        copies[copy.lastPathComponent, default: Copy(parts: [])].parts.append((pages, source))
    }

    /// Whether it is still there and has nothing of what is deleted.
    func isThere(_ copy: URL, without deleted: DeletedPages) -> Bool {
        copies[copy.lastPathComponent].map { $0.isInUse && !$0.has(deleted) } ?? false
    }

    /// Nobody uses it any longer. What can't be removed now is tried again when it has to be erased.
    public func remove(_ copy: URL) {
        let name = copy.lastPathComponent
        copies[name]?.isInUse = false
        do {
            try Self.erase(copy)
        } catch {
            return Self.log.error("A temporary copy is left: \(String(describing: error), privacy: .public)")
        }
        guard copies.removeValue(forKey: name) != nil, erasingWaits else { return }
        erasingWaits = false
        Task { await isGone() }
    }

    /// Makes sure that no copy of these pages is there, nor can come. Throws while one is in use, or can't
    /// be removed.
    func erase(_ deleted: DeletedPages) throws {
        keptOut = deleted
        guard !deleted.isEmpty else { return }
        for file in try folders.flatMap(Self.files) + soundsOfEarlierVersions() {
            // Nothing says any more what is in one that isn't known.
            let copy = copies[file.lastPathComponent]
            guard copy.map({ !$0.isInUse && $0.has(deleted) }) ?? true else { continue }
            try Self.erase(file)
            copies[file.lastPathComponent] = nil
        }
        erasingWaits = copies.values.contains { $0.isInUse && $0.has(deleted) }
        if erasingWaits { throw InUse() }
    }

    /// Whatever is there when the app starts belongs to something the app did not live to end.
    public func removeAll() {
        for file in folders + ((try? soundsOfEarlierVersions()) ?? []) { try? Self.erase(file) }
    }

    /// Versions before these folders left their sound beside them.
    private func soundsOfEarlierVersions() throws -> [URL] {
        try Self.files(in: folder).filter { $0.pathExtension == "caf" }
    }

    private static func erase(_ file: URL) throws {
        do { try FileManager.default.removeItem(at: file) } catch CocoaError.fileNoSuchFile {}
    }

    private static func files(in folder: URL) throws -> [URL] {
        do {
            return try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        } catch CocoaError.fileReadNoSuchFile {
            return []
        }
    }
}
