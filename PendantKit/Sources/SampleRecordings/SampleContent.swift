import Foundation
import PendantKit
import PendantSimulator

/// The bundled conversations, and what a server would have made of them.
struct SampleContent: Decodable, Sendable {
    struct Recording: Decodable, Sendable {
        /// Which audio it has: a file in Resources, or the simulated pendant's own speech.
        let audio: String
        /// Both are nil when nobody speaks in it.
        let title: String?
        let summary: String?
        let actionItems: [ActionItem]
        let lines: [Line]
    }

    struct ActionItem: Decodable, Sendable {
        let text: String
        let startMs: Int
        let endMs: Int
    }

    struct Line: Decodable, Sendable {
        let speaker: Int
        let startMs: Int
        let endMs: Int
        let text: String
        let words: [Word]
    }

    struct Word: Decodable, Sendable {
        let w: String
        let s: Int
        let e: Int
        let p: Double
    }

    /// One sentence of an answer, and the words in a question that ask for it.
    struct Topic: Decodable, Sendable {
        let recording: Int
        let line: Int
        let answer: String
        let words: Set<String>
    }

    let recordings: [Recording]
    /// About the day of the first two conversations.
    let recap: String
    let topics: [Topic]

    static func bundled() throws -> SampleContent {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(Self.self, from: Data(contentsOf: resource("samples", "json")))
    }

    fileprivate static func resource(_ name: String, _ type: String) throws -> URL {
        guard let url = Bundle.module.url(forResource: name, withExtension: type) else { throw CocoaError(.fileNoSuchFile) }
        return url
    }
}

/// When the conversations were had and which pages of the simulated pendant hold them.
struct SampleTimeline: Sendable {
    struct Entry: Sendable {
        let recording: SampleContent.Recording
        let startedAt: Date
        let pages: ClosedRange<Int>
        let durationMs: Int
    }

    /// Not the one other simulated pendants have, so that a sample page can be told from any other.
    static let storageInstance: UInt64 = 2026

    let entries: [Entry]
    /// Everything the pendant holds. The last page is the one it is writing.
    let pages: [SimulatedPendant.Page]

    init(_ content: SampleContent, now: Date, calendar: Calendar) throws {
        let yesterday = calendar.date(byAdding: .day, value: -1, to: now) ?? now
        let starts = [
            calendar.date(bySettingHour: 7, minute: 50, second: 0, of: yesterday) ?? yesterday,
            calendar.date(bySettingHour: 8, minute: 12, second: 0, of: yesterday) ?? yesterday,
            calendar.date(bySettingHour: 14, minute: 40, second: 0, of: yesterday) ?? yesterday,
            now.addingTimeInterval(-20 * 60),
        ]
        var entries: [Entry] = []
        var pages: [SimulatedPendant.Page] = []
        let firstIndex = 100
        for (recording, start) in zip(content.recordings, starts) {
            let packets = recording.audio == "speech"
                ? SimulatedPendant.speech
                : SimulatedPendant.packets(in: try SampleContent.resource(recording.audio, "opuspackets"))
            let audio = SimulatedPendant.audioPages(packets, firstIndex: firstIndex + pages.count, startingAt: start)
            guard let first = audio.first, let last = audio.last else { throw CocoaError(.fileReadCorruptFile) }
            entries.append(Entry(
                recording: recording, startedAt: start, pages: first.index...last.index,
                // A packet is 20 milliseconds.
                durationMs: packets.count * 20
            ))
            pages += audio
            // The newest pages are never freed. These quiet ones let the pendant free every conversation.
            for minute in 1...15 {
                pages.append(SimulatedPendant.telemetryPage(firstIndex + pages.count, at: start.addingTimeInterval(Double(minute) * 60)))
            }
        }
        self.entries = entries
        self.pages = pages
    }
}
