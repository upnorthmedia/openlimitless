import PendantKit

/// What makes the server's recording and this iPhone's the same one.
public struct RecordingKey: Codable, Hashable, Sendable {
    public let pendantId: UInt64
    public let storageInstance: UInt64
    public let firstPage: Int

    public init(pendantId: UInt64, storageInstance: UInt64, firstPage: Int) {
        self.pendantId = pendantId
        self.storageInstance = storageInstance
        self.firstPage = firstPage
    }

    var source: PageStore.Source { .init(deviceID: pendantId, storageInstance: storageInstance) }

    /// Whether a part of the recording was deleted. Its first page alone doesn't tell: what is left of a
    /// recording can keep that page, and with it the key of words that say what was deleted.
    func isDeleted(_ deleted: DeletedPages, through lastPage: Int) -> Bool {
        deleted.overlap(pages(through: lastPage), from: source)
    }

    func pages(through lastPage: Int) -> ClosedRange<Int> { firstPage...max(firstPage, lastPage) }
}

extension ServerRecording {
    public var key: RecordingKey {
        RecordingKey(pendantId: pendantId, storageInstance: storageInstance, firstPage: firstPage)
    }

    /// Whether a part of it was deleted. The server's answer can be from before it heard of that.
    public func isDeleted(_ deleted: DeletedPages) -> Bool {
        key.isDeleted(deleted, through: lastPage)
    }
}
