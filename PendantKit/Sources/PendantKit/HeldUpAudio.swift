import Foundation

/// Audio the pendant holds and keeps leaving out of its downloads. It can't be cleared
/// without a saved copy, and the pendant can't clear anything after it either.
public struct HeldUpAudio: Codable, Equatable, Sendable {
    public enum Shape: String, Codable, Sendable {
        /// The pendant sends what comes after it.
        case passedOver
        /// The pendant sends nothing from there on.
        case stoppedThere
    }

    /// The oldest page held up. The misses below are this page's.
    public let oldestPage: Int
    public let pages: Int
    /// What the pendant did at the oldest one in the last sync that counts.
    public let shape: Shape
    /// Syncs that ran to their end without this page, since it last arrived if it ever did.
    public let syncs: Int
    /// How many connections to the pendant those syncs were spread over.
    public let connections: Int
    public let firstMissedAt: Date
    public let lastMissedAt: Date
    /// False when other finished pages did not arrive in the last download either.
    public let isEverythingElseSaved: Bool

    /// The most audio that is held up: a page holds 72 packets of 20 ms at most.
    public var duration: Duration { .milliseconds(1440) * pages }

    /// Missed often enough, over more than one connection and for long enough that another
    /// sync is unlikely to bring it. For a skip that holds only of `PageStore.heldUpAudioForSkip`: the
    /// notice also counts misses from before a page that nothing on the drive tells of.
    public var isLasting: Bool {
        syncs >= 3 && connections >= 2 && lastMissedAt.timeIntervalSince(firstMissedAt) >= 24 * 60 * 60
    }
}

/// How one download went, for the pages it left behind.
struct DownloadReport: Sendable {
    /// Every finished page the pendant said it holds.
    let offered: Range<Int>
    let arrived: IndexSet
    /// The page after the last one that arrived, when the pendant then answered that it still
    /// holds the same pages.
    let stoppedAt: Int?
    /// False when a message was incomplete or could not be decoded, or the sync did not run to
    /// its end. The pendant may have sent any missing page then.
    let isConclusive: Bool
    /// Pages that came since the last report without anything about them being written.
    let lostArrivals: IndexSet
    /// How many pages `PageStore.pageCame` had been told of.
    let arrivals: Int
    /// Numbers the link. Nil for one iOS handed back, which can be the one before.
    let connection: Int?
    let endedAt: Date
}
