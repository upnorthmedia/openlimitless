import Foundation
import PendantKit

// The shapes of the server's API for deleting. Property names follow its JSON through snake case conversion.

struct DeletionRequest: Encodable {
    let id: String
    let pendantId: String
    let storageInstance: String
    let firstPage: Int
    let lastPage: Int

    init(_ deletion: Deletion) {
        id = deletion.id.uuidString.lowercased()
        pendantId = String(deletion.source.deviceID)
        storageInstance = String(deletion.source.storageInstance)
        firstPage = deletion.pages.lowerBound
        lastPage = deletion.pages.upperBound
    }
}

struct ServerDeletion: Decodable, Sendable {
    let id: UUID
    let pendantId: String
    let storageInstance: String
    let firstPage: Int
    let lastPage: Int
    let scope: String
    let status: String
    let askedAt: Date
    let eraseAfter: Date
    let undoneAt: Date?

    /// Nil for a kind this version of the app doesn't know. Taking it for a whole recording could erase
    /// more than somebody asked for.
    var known: Deletion? {
        guard scope == "all", let status = Deletion.ServerStatus(rawValue: status), firstPage <= lastPage,
              let device = UInt64(pendantId), let instance = UInt64(storageInstance) else { return nil }
        return Deletion(
            id: id, source: .init(deviceID: device, storageInstance: instance), pages: firstPage...lastPage,
            askedAt: askedAt, eraseAfter: eraseAfter, undoneAt: undoneAt, serverStatus: status
        )
    }
}

struct DeletionAnswer: Decodable, Sendable {
    let restoreId: String
    let deletion: ServerDeletion
}

struct DeletionsAnswer: Decodable, Sendable {
    let restoreId: String
    let deletions: [ServerDeletion]
    /// Pass this as `after` for what changes later.
    let nextAfter: String
    let more: Bool
}
