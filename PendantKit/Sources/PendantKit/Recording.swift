import Foundation

/// A stretch of audio without a long silence in it.
public struct Recording: Identifiable, Hashable, Sendable {
    public struct ID: Hashable, Sendable {
        let source: PageStore.Source
        let firstPage: Int
    }

    public let source: PageStore.Source
    public let pages: ClosedRange<Int>
    /// Nil when the pendant did not know the time.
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

        var endsAt: Int64 { startedAt + Int64(Double(packets) * FlashPage.packetDuration * 1000) }
    }

    /// The pendant stops storing audio when nobody is speaking. A pause longer than this
    /// starts a new recording.
    static let maximumPause: Int64 = 5 * 60 * 1000
    /// 2020-01-01. Earlier values are time since the pendant started, not dates.
    private static let earliestDate: Int64 = 1_577_836_800_000

    private var finished: [Recording] = []
    private var current: [Page] = []

    mutating func add(_ page: Page) {
        if let last = current.last {
            let pause = page.startedAt - last.endsAt
            if last.source != page.source || abs(pause) > Self.maximumPause { close() }
        }
        current.append(page)
    }

    mutating func finish() -> [Recording] {
        close()
        // Undated recordings go last, still newest first within themselves.
        return finished.sorted {
            ($0.startedAt ?? .distantPast, $0.pages.lowerBound) > ($1.startedAt ?? .distantPast, $1.pages.lowerBound)
        }
    }

    private mutating func close() {
        guard let first = current.first, let last = current.last else { return }
        finished.append(Recording(
            source: first.source,
            pages: first.index...last.index,
            startedAt: first.startedAt >= Self.earliestDate
                ? Date(timeIntervalSince1970: Double(first.startedAt) / 1000) : nil,
            duration: Double(current.reduce(0) { $0 + $1.packets }) * FlashPage.packetDuration,
            hasEncryptedAudio: current.contains { $0.encryptedChunks > 0 }
        ))
        current = []
    }
}
