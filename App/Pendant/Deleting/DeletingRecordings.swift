import PendantKit
import ServerKit
import SwiftUI

/// Deletes recordings once the person has read what that does. Its label is the trash can everywhere.
struct DeleteButton: View {
    let recordings: [Recording]
    var whenDeleted: () -> Void = {}

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @State private var isConfirming = false
    @State private var failed = false

    var body: some View {
        Button("Delete", systemImage: "trash") { isConfirming = true }
            .confirmationDialog(title, isPresented: $isConfirming, titleVisibility: .visible) {
                Button("Delete", role: .destructive, action: delete)
            } message: {
                Text(consequence)
            }
            .alert("Can't delete this now", isPresented: $failed) {
                Button("Close") {}
            } message: {
                Text("Nothing was deleted. Close the app and open it again, then try once more.")
            }
    }

    private var title: String { recordings.count == 1 ? "Delete this recording?" : "Delete \(recordings.count) recordings?" }

    private var consequence: String {
        let (it, isErased) = recordings.count == 1 ? ("it", "it's erased") : ("them", "they're erased")
        let places = server.serverID == nil ? "this iPhone" : "this iPhone and your server"
        return "For 30 days you can put \(it) back, under Recently deleted in Settings. Then \(isErased) from \(places)."
    }

    private func delete() {
        Task {
            do {
                guard let deletions = model.deletions else { throw CocoaError(.fileWriteUnknown) }
                try await deletions.delete(recordings)
                whenDeleted()
            } catch {
                failed = true
            }
        }
    }
}
