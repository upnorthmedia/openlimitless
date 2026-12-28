import Foundation
import Observation
import PendantKit

/// The titles and recaps the server's model wrote, and which recordings have no words: from the cache at once,
/// then from the server for as long as someone looks at the app. Without a model there are no titles or recaps.
@MainActor @Observable
public final class RecordingSummaries {
    struct Overview: Codable, Equatable, Sendable {
        var titles: [RecordingKey: Title] = [:]
        /// Newest first.
        var recaps: [Recap] = []
        /// The recordings in which the server heard nobody speak, each with the last page it listened to. Nil when an
        /// earlier version saved this.
        var wordless: [RecordingKey: Int]?

        mutating func take(_ recording: ServerRecording) {
            titles[recording.key] = recording.title.map { Title($0, lastPage: recording.lastPage) }
            wordless = wordless ?? [:]
            wordless?[recording.key] = recording.hasWords == false ? recording.lastPage : nil
        }

        func without(_ deleted: DeletedPages) -> Overview {
            Overview(
                titles: titles.filter { !$0.key.isDeleted(deleted, through: $0.value.lastPage) },
                recaps: recaps.filter { !$0.isAbout(deleted) },
                wordless: wordless?.filter { !$0.key.isDeleted(deleted, through: $0.value) }
            )
        }
    }

    struct Title: Codable, Equatable, Sendable {
        let text: String
        /// The last page of what it was written from. `Int.max` when an earlier version saved it without:
        /// any page from the first on may have been part of it.
        let lastPage: Int

        init(_ text: String, lastPage: Int) {
            self.text = text
            self.lastPage = lastPage
        }

        init(from decoder: any Decoder) throws {
            if let text = try? decoder.singleValueContainer().decode(String.self) {
                self.init(text, lastPage: .max)
            } else {
                let saved = try decoder.container(keyedBy: CodingKeys.self)
                self.init(try saved.decode(String.self, forKey: .text), lastPage: try saved.decode(Int.self, forKey: .lastPage))
            }
        }
    }

    /// How often something was corrected on the server from here. What it answered before that can lack it.
    public private(set) var timesCorrected = 0
    private var overview = Overview()
    /// Whose `overview` is.
    private var serverID: String?
    private let cache: TranscriptCache
    private let pause: Duration

    public init(cache: TranscriptCache, pause: Duration = .seconds(30)) {
        self.cache = cache
        self.pause = pause
    }

    /// One that was written from a deleted recording stays away until the server has written another.
    public func title(of key: RecordingKey, without deleted: DeletedPages = .init()) -> String? {
        overview.titles[key].flatMap { key.isDeleted(deleted, through: $0.lastPage) ? nil : $0.text }
    }

    /// Whether the server listened to all of a recording and heard nobody speak. One that has grown since waits for
    /// its next transcript.
    public func isWordless(_ key: RecordingKey, lastPage: Int) -> Bool {
        overview.wordless?[key].map { $0 >= lastPage } ?? false
    }

    /// Shows and keeps the title of a recording in which something was just corrected, instead of waiting for the next
    /// answer.
    public func corrected(_ key: RecordingKey, title: String?, lastPage: Int) async {
        timesCorrected += 1
        overview.titles[key] = title.map { Title($0, lastPage: lastPage) }
        if let serverID { try? await cache.save(overview, from: serverID) }
    }

    /// The recaps, each at the newest of its recordings that is among these. A day of the server can end
    /// at another hour than a day of this iPhone, and this way a recap is always beside what it is about.
    ///
    /// One that was written from a deleted recording stays away until the server has written it again without.
    public func recaps(for keys: some Sequence<RecordingKey>, without deleted: DeletedPages = .init()) -> [RecordingKey: [Recap]] {
        let keys = Set(keys)
        return overview.recaps.filter { $0.hasSomethingToShow && !$0.isAbout(deleted) }.reduce(into: [:]) { places, recap in
            if let newest = recap.recordings.last(where: { keys.contains($0.key) }) { places[newest.key, default: []].append(recap) }
        }
    }

    /// Cancel it when the app leaves the screen, and start it again when it is back or the server is another.
    public func follow(_ connection: ServerConnection) async {
        let serverID = connection.serverID
        if serverID != self.serverID {
            overview = Overview()
            self.serverID = serverID
            if let serverID, let saved = await cache.overview(from: serverID), self.serverID == serverID { overview = saved }
        }
        guard let serverID else { return }
        var hasAskedForAll = false
        while !Task.isCancelled {
            let timesCorrected = timesCorrected
            do {
                // Any recording can have got its title while nobody looked. After that only the newest are likely to.
                let current = try await hasAskedForAll ? newest(on: connection) : all(on: connection)
                // While the answers were on their way, the person may have connected to another server.
                guard connection.serverID == serverID, self.serverID == serverID else { return }
                // They may also have corrected something, and the answers can be from before that.
                guard self.timesCorrected == timesCorrected else { continue }
                hasAskedForAll = true
                if current != overview {
                    overview = current
                    // Without a saved copy they are only missing the next time the server is away.
                    try? await cache.save(current, from: serverID)
                }
            } catch ServerError.deviceRefused, ServerError.notPaired {
                return
            } catch {} // What was written before stays on screen, and the server screen says what is wrong.
            try? await Task.sleep(for: pause)
        }
    }

    private func all(on connection: ServerConnection) async throws -> Overview {
        var all = Overview()
        for recording in try await connection.allRecordings() { all.take(recording) }
        var before: String?
        repeat {
            let day = before
            let answer = try await connection.perform { try await $0.recaps(before: day) }
            all.recaps += answer.recaps
            before = answer.nextBefore
        } while before != nil
        return all
    }

    private func newest(on connection: ServerConnection) async throws -> Overview {
        var current = overview
        for recording in try await connection.perform({ try await $0.recordings() }).recordings {
            current.take(recording)
        }
        let newest = try await connection.perform { try await $0.recaps(limit: 7) }
        let older = newest.nextBefore.map { oldest in current.recaps.filter { $0.day < oldest } }
        current.recaps = newest.recaps + (older ?? [])
        return current
    }
}

extension Recap {
    fileprivate func isAbout(_ deleted: DeletedPages) -> Bool { recordings.contains { $0.isDeleted(deleted) } }

    /// The server lists a day once one of its recordings has a summary, before the recap is written.
    fileprivate var hasSomethingToShow: Bool { text != nil || status == .failed || !actionItems.isEmpty }

    /// What is left to do, from the newest recording to the oldest, as recordings are listed. Within one,
    /// in the order it was said.
    public var newestFirst: [(recording: ServerRecording, item: ActionItem)] {
        recordings.reversed().flatMap { recording in
            actionItems.filter { $0.recordingId == recording.id }.map { (recording, $0) }
        }
    }
}
