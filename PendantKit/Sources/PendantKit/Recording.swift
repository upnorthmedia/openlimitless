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

    public var id: ID { ID(source: source, firstPage: pages.lowerBound) }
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

    private var finished: [Recording] = []
    private var current: [Page] = []

    mutating func add(_ page: Page) {
        if let last = current.last {
            let pause = page.audioStartsAt - last.audioEndsAt
            if last.source != page.source || abs(pause) > Self.maximumPause { close(before: page) }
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
        finished.append(Recording(
            source: first.source,
            pages: first.index...last.index,
            startedAt: first.audioStartsAt >= Self.earliestDate && !unsetClock
                ? Date(timeIntervalSince1970: Double(first.audioStartsAt) / 1000) : nil,
            duration: Double(current.reduce(0) { $0 + $1.packets }) * FlashPage.packetDuration,
            hasEncryptedAudio: current.contains { $0.encryptedChunks > 0 }
        ))
        current = []
    }
}
