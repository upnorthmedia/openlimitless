import Foundation

/// A stretch of audio without a long silence in it.
public struct Recording: Identifiable, Hashable, Sendable {
    public struct ID: Hashable, Sendable {
        let source: PageStore.Source
        let firstPage: Int
    }

    public let source: PageStore.Source
    public let pages: ClosedRange<Int>
    /// When its first sound was recorded. Nil when the pendant did not know the time.
    public let startedAt: Date?
    /// Playable audio, not counting pauses the pendant skipped.
    public let duration: TimeInterval
    /// Audio this app cannot play, because it was encrypted for another app.
    public let hasEncryptedAudio: Bool
    /// What the pendant's clock said at the start of the playable audio, and wherever it had moved by
    /// something else than what plays. Empty when the pendant did not know the time.
    let clock: [ClockReading]

    public var id: ID { ID(source: source, firstPage: pages.lowerBound) }

    /// When the sound this far into the audio was recorded. The audio leaves out the pauses the pendant
    /// skipped, so this is not the start plus the distance.
    public func date(at milliseconds: Int) -> Date? {
        let place = Int64(milliseconds)
        // Transcription engines often put the first word after a pause too early, mostly by up to 0.2
        // seconds, which would give it a time from before the pause. Allowing for more would misplace a
        // short reply said just before one.
        guard let reading = clock.last(where: { $0.place <= place + 200 }) else { return nil }
        return Date(timeIntervalSince1970: Double(reading.time(at: max(place, reading.place))) / 1000)
    }
}

/// Both are milliseconds: into a recording's playable audio, and on the pendant's clock.
struct ClockReading: Hashable, Sendable {
    let place: Int64
    let time: Int64

    func time(at place: Int64) -> Int64 { time + place - self.place }
}

struct RecordingBuilder {
    struct Page {
        let source: PageStore.Source
        let index: Int
        let startedAt: Int64
        let packets: Int
        let encryptedChunks: Int
        /// `FlashPage.audio`.
        let audio: Range<Int64>

        var audioStartsAt: Int64 { startedAt + audio.lowerBound }
        var audioEndsAt: Int64 { startedAt + audio.upperBound }
    }

    /// The pendant stops storing audio when nobody is speaking. A pause longer than this
    /// starts a new recording.
    static let maximumPause: Int64 = 5 * 60 * 1000
    /// 2020-01-01. Earlier values are time since the pendant started, not dates.
    private static let earliestDate: Int64 = 1_577_836_800_000
    /// While the pendant runs, one page covers a few minutes of quiet at most. Neighboring pages
    /// further apart than this had the clock changed between them, or the pendant off.
    private static let clockJump: Int64 = 60 * 60 * 1000

    /// Pages someone deleted. They are left out, and the recording before them ends there, also once
    /// they are gone. The server does the same, so both still find the recordings around them alike.
    var deleted: [PageStore.Source: [ClosedRange<Int>]] = [:]

    private var finished: [Recording] = []
    private var current: [Page] = []

    mutating func add(_ page: Page) {
        let deleted = deleted[page.source] ?? []
        if deleted.contains(where: { $0.contains(page.index) }) { return }
        if let last = current.last {
            let pause = page.audioStartsAt - last.audioEndsAt
            if last.source != page.source || abs(pause) > Self.maximumPause
                || deleted.contains(where: { $0.overlaps(last.index...page.index) }) { close(before: page) }
        }
        current.append(page)
    }

    mutating func finish() -> [Recording] {
        close(before: nil)
        // Undated recordings go last, still newest first within themselves.
        return finished.sorted {
            ($0.startedAt ?? .distantPast, $0.pages.lowerBound) > ($1.startedAt ?? .distantPast, $1.pages.lowerBound)
        }
    }

    /// The pendant can date its first page before it has been told the time. That page is left alone,
    /// under a second long, and the very next page has a date far from it. Being followed by the
    /// very next page also means no earlier page shares its recording.
    ///
    /// Only the date is dropped. Nothing stored shows that the page's audio runs on into the next
    /// recording, and moving it there would change the first page the phone finds a transcript by.
    private static func hasUnsetClock(_ page: Page, followedBy next: Page) -> Bool {
        page.encryptedChunks == 0 && Double(page.packets) * FlashPage.packetDuration < 1
            && next.source == page.source && next.index == page.index + 1 && next.startedAt >= earliestDate
            && abs(next.startedAt - page.startedAt) > clockJump
    }

    private mutating func close(before next: Page?) {
        guard let first = current.first, let last = current.last else { return }
        let unsetClock = next.map { Self.hasUnsetClock(first, followedBy: $0) } == true
        let isDated = first.audioStartsAt >= Self.earliestDate && !unsetClock
        finished.append(Recording(
            source: first.source,
            pages: first.index...last.index,
            startedAt: isDated ? Date(timeIntervalSince1970: Double(first.audioStartsAt) / 1000) : nil,
            duration: Double(current.reduce(0) { $0 + $1.packets }) * FlashPage.packetDuration,
            hasEncryptedAudio: current.contains { $0.encryptedChunks > 0 },
            clock: isDated ? Self.clock(of: current) : []
        ))
        current = []
    }

    private static func clock(of pages: [Page]) -> [ClockReading] {
        let packet = Int64(FlashPage.packetDuration * 1000)
        var clock: [ClockReading] = []
        var place: Int64 = 0
        func read(_ time: Int64, at place: Int64) {
            if let last = clock.last, abs(last.time(at: place) - time) <= packet { return }
            clock.append(ClockReading(place: place, time: time))
        }
        for page in pages where page.packets > 0 {
            let length = Int64(page.packets) * packet
            read(page.audioStartsAt, at: place)
            // Quiet inside a page: its first and last packets still have known times. In the pages captured
            // from a real pendant, speech after quiet puts one packet at the end of a page and goes on in the next.
            if page.audioEndsAt - page.audioStartsAt > length { read(page.audioEndsAt - packet, at: place + length - packet) }
            place += length
        }
        return clock
    }
}
