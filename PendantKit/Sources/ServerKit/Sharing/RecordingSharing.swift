import Foundation
import Observation
import PendantKit

/// Makes the files for sharing recordings: the sound as M4A, and the words as text when there are any.
@MainActor @Observable
public final class RecordingSharing {
    public struct Progress: Equatable, Sendable {
        public let done: Int
        public let total: Int
    }

    /// Nil unless files are being made.
    public private(set) var progress: Progress?

    private let connection: ServerConnection
    private let cache: TranscriptCache
    private let hidden: @MainActor () -> DeletedPages
    private let copies: TemporaryCopies
    private let timeZone: TimeZone
    private let locale: Locale

    /// A recording was deleted while its files were made.
    public struct Deleted: Error {}

    /// - Parameter hidden: what is deleted, each time it is asked.
    public init(
        connection: ServerConnection, cache: TranscriptCache, hidden: @escaping @MainActor () -> DeletedPages,
        copies: TemporaryCopies = .app, timeZone: TimeZone = .current, locale: Locale = .current
    ) {
        self.connection = connection
        self.cache = cache
        self.hidden = hidden
        self.copies = copies
        self.timeZone = timeZone
        self.locale = locale
    }

    /// If it throws or the task is cancelled, nothing is left behind.
    ///
    /// - Parameter packets: reads a recording's sound.
    public func files(for recordings: [Recording], packets: (Recording) async throws -> [Data]) async throws -> SharedFiles {
        defer { progress = nil }
        var files = try SharedFiles(of: recordings, in: copies)
        do {
            for (done, recording) in recordings.enumerated() {
                progress = Progress(done: done, total: recordings.count)
                let url = files.url(for: recording, timeZone: timeZone)
                let sound = url.appendingPathExtension("m4a")
                try await Self.write(try await packets(recording), to: sound)
                files.urls.append(sound)
                if recording.hasEncryptedAudio { files.encrypted += 1 }
                if let words = try await words(of: recording, for: &files) {
                    let text = url.appendingPathExtension("txt")
                    try Data(words.utf8).write(to: text, options: .atomic)
                    files.urls.append(text)
                }
                try Task.checkCancellation()
                guard files.canBeShared(without: hidden()) else { throw Deleted() }
            }
            return files
        } catch {
            files.remove()
            throw error
        }
    }

    @concurrent private static func write(_ packets: [Data], to url: URL) async throws {
        try M4AFile.write(packets, to: url)
    }

    private func words(of recording: Recording, for files: inout SharedFiles) async throws -> String? {
        guard let serverID = connection.serverID else { return nil }
        let key = RecordingKey(
            pendantId: recording.source.deviceID, storageInstance: recording.source.storageInstance,
            firstPage: recording.pages.lowerBound
        )
        var entry: TranscriptCache.Entry?
        // Each try can take a quarter of a minute, so a server that did not answer is asked once.
        if files.serverProblem == nil {
            do {
                let answer = try await connection.perform {
                    try await $0.transcript(pendantId: key.pendantId, storageInstance: key.storageInstance, firstPage: key.firstPage)
                }
                if answer.transcript.status == .ready {
                    entry = .init(serverID: serverID, lastPage: answer.recording.lastPage, transcript: answer.transcript)
                }
            } catch ServerError.notFound {
            } catch {
                files.serverProblem = error as? ServerError
            }
        }
        // The person may have connected to another server meanwhile. One server's words are not another's.
        guard connection.serverID == serverID else { return nil }
        if entry == nil { entry = await cache.entry(for: key, from: serverID) }
        guard let entry, !key.isDeleted(hidden(), through: entry.lastPage) else {
            files.withoutWords += 1
            return nil
        }
        try files.addWords(of: key, through: entry.lastPage)
        return entry.transcript.text(
            of: recording, isMissingTheEnd: entry.lastPage < recording.pages.upperBound, timeZone: timeZone, locale: locale
        )
    }
}
