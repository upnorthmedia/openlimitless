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
}

extension ServerRecording {
    public var key: RecordingKey {
        RecordingKey(pendantId: pendantId, storageInstance: storageInstance, firstPage: firstPage)
    }
}
