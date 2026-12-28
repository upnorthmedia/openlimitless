import Foundation
import PendantKit

/// Makes this phone and its server agree on what is deleted.
///
/// What others did comes first, so that this phone's own undos and deletions meet the list as it is.
/// Every request is safe to repeat, and what was answered is written down one by one, so a link that
/// drops loses nothing.
struct DeletionExchange {
    let store: PageStore
    let server: ServerConnection
    let now: @Sendable () -> Date
    /// Runs after each answer that was written down. The next one can take long, or never come.
    let heard: @MainActor () async -> Void

    @MainActor func run(as pairing: ServerConnection.Pairing) async throws {
        // Also when the database is restored, the server starts from its backup and has to hear everything again.
        let holder = [pairing.server.id, pairing.owner.id, pairing.server.restoreId].joined(separator: " ")
        try await store.agree(with: holder)
        try await followOthers(holder, pairing)

        // Undos go first: one undoes every deletion that waits on the same pages, also a newer one.
        for deletion in try await store.deletions() where deletion.undoneAt != nil && deletion.waitsForServer(at: now()) {
            do {
                try await follow(try await server.perform { try await $0.undo(deletion.id) }, holder, pairing)
            } catch ServerError.notFound {
                try await store.stopUndoing(deletion, as: .undone)
            } catch ServerError.refused(status: 409, _, _) {
                try await store.stopUndoing(deletion, as: .erased)
            }
        }
        for deletion in try await store.deletions() where deletion.undoneAt == nil && deletion.serverStatus == nil {
            let request = DeletionRequest(deletion, at: now())
            try await follow(try await server.perform { try await $0.delete(request) }, holder, pairing)
        }
        for deletion in try await store.deletions() where deletion.undoneAt == nil && deletion.waitsForServer(at: now()) {
            do {
                try await follow(try await server.perform { try await $0.erase(deletion.id) }, holder, pairing)
            } catch ServerError.refused(status: 409, _, _) {
                // Somebody put it back elsewhere just now. The list says so next time.
            }
        }
    }

    @MainActor private func followOthers(_ holder: String, _ pairing: ServerConnection.Pairing) async throws {
        var after = try await store.deletionCursor(of: holder)
        while true {
            let asked = after
            let answer = try await server.perform { try await $0.deletions(after: asked) }
            guard answer.restoreId == pairing.server.restoreId else { throw BackupStore.ServerRestored() }
            let now = now()
            try await store.follow(answer.deletions.compactMap { $0.known(at: now) }, upTo: answer.nextAfter, from: holder, at: now)
            await heard()
            guard answer.more, answer.nextAfter != asked else { return }
            after = answer.nextAfter
        }
    }

    @MainActor private func follow(_ answer: DeletionAnswer, _ holder: String, _ pairing: ServerConnection.Pairing) async throws {
        guard answer.restoreId == pairing.server.restoreId else { throw BackupStore.ServerRestored() }
        let now = now()
        guard let deletion = answer.deletion.known(at: now) else { throw ServerError.unexpectedAnswer(status: 200) }
        try await store.follow([deletion], from: holder, at: now)
        await heard()
    }
}
