import Foundation

/// Pages of one pendant storage that someone deleted. They are hidden from the moment this is saved,
/// and stay hidden when they arrive later, unless the deletion is undone.
public struct Deletion: Identifiable, Hashable, Sendable {
    /// What the server last said of it.
    public enum ServerStatus: String, Sendable {
        case waiting, erasing, erased, undone
    }

    /// Made by whoever deletes, so that sending it twice deletes once.
    public let id: UUID
    public let source: PageStore.Source
    public let pages: ClosedRange<Int>
    public let askedAt: Date
    /// It can be undone until then. "Delete now" moves it forward.
    public let eraseAfter: Date
    /// When this phone had checked that nothing of it is left here.
    public let erasedAt: Date?
    public let undoneAt: Date?
    /// Nil until the server has it.
    public let serverStatus: ServerStatus?

    /// How long a deletion can be undone.
    public static let timeToUndo: TimeInterval = 30 * 24 * 60 * 60

    public init(
        id: UUID = UUID(), source: PageStore.Source, pages: ClosedRange<Int>, askedAt: Date, eraseAfter: Date? = nil,
        erasedAt: Date? = nil, undoneAt: Date? = nil, serverStatus: ServerStatus? = nil
    ) {
        self.id = id
        self.source = source
        self.pages = pages
        self.askedAt = askedAt
        self.eraseAfter = eraseAfter ?? askedAt + Self.timeToUndo
        self.erasedAt = erasedAt
        self.undoneAt = undoneAt
        self.serverStatus = serverStatus
    }

    public func isDue(at now: Date) -> Bool { undoneAt == nil && eraseAfter.milliseconds <= now.milliseconds }

    /// Whether the server still has to hear of something: what was done to it here, or that its time is
    /// over, because a server that doesn't read what was left of it counts from a later day.
    public func waitsForServer(at now: Date) -> Bool {
        if undoneAt != nil { return serverStatus == .waiting }
        return serverStatus == nil || isDue(at: now) && serverStatus == .waiting
    }

    public func overlaps(_ other: Deletion) -> Bool { source == other.source && pages.overlaps(other.pages) }
}

/// The pages that deletions name, by the storage they are from.
public struct DeletedPages: Equatable, Sendable {
    public private(set) var ranges: [PageStore.Source: [ClosedRange<Int>]]

    public init(_ deletions: some Sequence<Deletion> = []) {
        ranges = Dictionary(grouping: deletions, by: \.source).mapValues { $0.map(\.pages) }
    }

    public var isEmpty: Bool { ranges.isEmpty }

    public func overlap(_ pages: ClosedRange<Int>, from source: PageStore.Source) -> Bool {
        ranges[source]?.contains { $0.overlaps(pages) } ?? false
    }
}

/// A recording in Recently Deleted.
public struct DeletedRecording: Identifiable, Hashable, Sendable {
    /// Two phones can delete the same recording, so more than one deletion can hide it.
    public let deletions: [Deletion]
    /// Nil when the pendant did not know the time.
    public let startedAt: Date?
    public let duration: TimeInterval
    public let hasEncryptedAudio: Bool

    public var id: UUID { deletions[0].id }
    public var eraseAfter: Date { deletions.map(\.eraseAfter).min() ?? .distantPast }
}

extension Date {
    /// As the page database keeps it. Rounding can move a moment ahead, so times from there are compared
    /// like this too: otherwise what is due from now on would not be due yet.
    var milliseconds: Int64 { Int64((timeIntervalSince1970 * 1000).rounded()) }
}
