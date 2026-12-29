import Foundation
import Observation
import PendantKit

/// The titles and recaps the server's model wrote, who spoke, and which recordings have no words: from the cache at
/// once, then from the server for as long as someone looks at the app. Without a model there are no titles or recaps.
@MainActor @Observable
public final class RecordingSummaries {
    struct Overview: Codable, Equatable, Sendable {
        var titles: [RecordingKey: Title] = [:]
        /// Newest first.
        var recaps: [Recap] = []
        /// The recordings in which the server heard nobody speak, each with the last page it listened to. Nil when an
        /// earlier version saved this.
        var wordless: [RecordingKey: Int]?
        /// Who spoke, where the server says. Nil when an earlier version saved this.
        var people: [RecordingKey: People]?
        /// The recordings whose words aren't there. Nil when an earlier version saved this.
        var withoutTranscript: [RecordingKey: TranscriptStatus]?

        mutating func take(_ recording: ServerRecording) {
            titles[recording.key] = recording.title.map { Title($0, lastPage: recording.lastPage) }
            wordless = wordless ?? [:]
            wordless?[recording.key] = recording.hasWords == false ? recording.lastPage : nil
            people = people ?? [:]
            people?[recording.key] = recording.people.flatMap { $0.isEmpty ? nil : People(names: $0, lastPage: recording.lastPage) }
            withoutTranscript = withoutTranscript ?? [:]
            withoutTranscript?[recording.key] = recording.transcriptStatus == .ready ? nil : recording.transcriptStatus
        }

        func without(_ deleted: DeletedPages) -> Overview {
            Overview(
                titles: titles.filter { !$0.key.isDeleted(deleted, through: $0.value.lastPage) },
                recaps: recaps.filter { !$0.isAbout(deleted) },
                wordless: wordless?.filter { !$0.key.isDeleted(deleted, through: $0.value) },
                people: people?.filter { !$0.key.isDeleted(deleted, through: $0.value.lastPage) },
                withoutTranscript: withoutTranscript?.filter { !$0.key.isDeleted(deleted, through: $0.key.firstPage) }
            )
        }
    }

    struct People: Codable, Equatable, Sendable {
        let names: [String]
        /// The last page of what they were heard in.
        let lastPage: Int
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
    /// How often who somebody is was changed on the server from here.
    private var timesNamed = 0
    /// The wait for the next time the server is asked.
    private var nap: Task<Void, Never>?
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

    /// Who else spoke, by the names the owner gave them, whoever said most first. Empty while the server doesn't say.
    public func people(in key: RecordingKey, without deleted: DeletedPages = .init()) -> [String] {
        overview.people?[key].flatMap { key.isDeleted(deleted, through: $0.lastPage) ? nil : $0.names } ?? []
    }

    /// Why a recording has no words yet. Nil when it has them, or the server hasn't said.
    public func missingTranscript(of key: RecordingKey) -> TranscriptStatus? { overview.withoutTranscript?[key] }

    /// Asks about every recording again at once. The server uses a name wherever it hears the voice, so after somebody
    /// was named, renamed or removed from here, or marked as the owner, any of them can say others.
    ///
    /// The answer can take until the server is reachable again, and a name that was taken back may not show for so long.
    /// - Parameters:
    ///   - old: a name that is wrong now. The server gives no two people the same one.
    ///   - new: what stands in its place already.
    ///   - key: the one recording where it is wrong. Nil for all of them.
    func peopleChanged(without old: String? = nil, but new: String? = nil, in key: RecordingKey? = nil) async {
        timesNamed += 1
        nap?.cancel()
        guard let old, let people = overview.people else { return }
        overview.people = people.reduce(into: people) { people, heard in
            guard key == nil || key == heard.key, heard.value.names.contains(old) else { return }
            let names = heard.value.names.compactMap { $0 == old ? new : $0 }
            people[heard.key] = names.isEmpty ? nil : People(names: names, lastPage: heard.value.lastPage)
        }
        if let serverID { try? await cache.save(overview, from: serverID) }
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
        return overview.recaps.filter { !$0.isAbout(deleted) }.reduce(into: [:]) { places, recap in
            if let newest = recap.recordings.last(where: { keys.contains($0.key) }) { places[newest.key, default: []].append(recap) }
        }
    }

    /// How many things to do were said in each recording, whichever day's recap has them.
    public func toDoCounts(without deleted: DeletedPages = .init()) -> [RecordingKey: Int] {
        overview.recaps.filter { !$0.isAbout(deleted) }.flatMap(\.newestFirst).reduce(into: [:]) { counts, toDo in
            counts[toDo.recording.key, default: 0] += 1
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
        /// `timesNamed` when every recording was last asked about.
        var askedForAll: Int?
        while !Task.isCancelled {
            let timesCorrected = timesCorrected, timesNamed = timesNamed
            do {
                // Any recording can have got its title while nobody looked. After that only the newest are likely to.
                let current = try await askedForAll == timesNamed ? newest(on: connection) : all(on: connection)
                // While the answers were on their way, the person may have connected to another server.
                guard connection.serverID == serverID, self.serverID == serverID else { return }
                // They may also have corrected something, and the answers can be from before that.
                guard self.timesCorrected == timesCorrected, self.timesNamed == timesNamed else { continue }
                askedForAll = timesNamed
                if current != overview {
                    overview = current
                    // Without a saved copy they are only missing the next time the server is away.
                    try? await cache.save(current, from: serverID)
                }
            } catch ServerError.deviceRefused, ServerError.notPaired {
                return
            } catch {} // What was written before stays on screen, and the server screen says what is wrong.
            guard self.timesNamed == timesNamed else { continue }
            let nap = Task { [pause] in _ = try? await Task.sleep(for: pause) }
            self.nap = nap
            await withTaskCancellationHandler { await nap.value } onCancel: { nap.cancel() }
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

    /// The text, a sentence at a time. In one piece when it doesn't come apart cleanly, because half a sentence says
    /// something else.
    public var sentences: [String] {
        guard let text = text?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return [] }
        var sentences: [String] = []
        text.enumerateSubstrings(in: text.startIndex..., options: .bySentences) { sentence, _, _, _ in
            guard let sentence = sentence?.trimmingCharacters(in: .whitespacesAndNewlines), !sentence.isEmpty else { return }
            // The system also ends a sentence after "Mr." or "J.".
            if let last = sentences.last, last.endsWithAnAbbreviation {
                sentences[sentences.count - 1] = "\(last) \(sentence)"
            } else {
                sentences.append(sentence)
            }
        }
        return sentences.allSatisfy(\.isWholeSentence) ? sentences : [text]
    }

    /// What is left to do, with what was said last first, as recordings are listed.
    public var newestFirst: [(recording: ServerRecording, item: ActionItem)] {
        recordings.reversed().flatMap { recording in
            actionItems.filter { $0.recordingId == recording.id }.sorted { $0.startMs > $1.startMs }.map { (recording, $0) }
        }
    }
}

private extension String {
    /// A short word with a capital before its period, such as "Mr." or "St.", or an initial. "Ben." looks the same, and
    /// then two sentences stay on one line.
    var endsWithAnAbbreviation: Bool {
        guard last == ".", let word = split(separator: " ").last?.dropLast(), word.first?.isUppercase == true else { return false }
        return word.count == 1 || word.count < 5 && word.dropFirst().allSatisfy(\.isLowercase)
    }

    /// Not a line of a list, a heading or what is left of a sentence.
    var isWholeSentence: Bool {
        guard let end = last(where: { !"\"'”’)]".contains($0) }), ".!?…".contains(end) else { return false }
        return first?.isLowercase == false && split(separator: " ").count > 2
    }
}
