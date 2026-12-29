import PendantKit
import ServerKit
import SwiftUI

/// Deletes recordings once the person has read what that does. Its label is the trash can everywhere.
struct DeleteButton: View {
    let recordings: [Recording]
    var whenDeleted: () -> Void = {}

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    /// What the question is about. The list can change while it is open, and with it `recordings`.
    @State private var asked: [Recording] = []
    @State private var isConfirming = false
    @State private var failed = false

    var body: some View {
        Button("Delete", systemImage: "trash") {
            asked = recordings
            isConfirming = true
        }
            .confirms(title, consequence, button: "Delete", isPresented: $isConfirming, action: delete)
            .alert("Can't delete this now", isPresented: $failed) {
                Button("Close") {}
            } message: {
                Text("Nothing was deleted. Close the app and open it again, then try once more.")
            }
    }

    private var title: String { asked.count == 1 ? "Delete this recording?" : "Delete \(asked.count) recordings?" }

    /// What goes comes first, in case only the start is read.
    private var consequence: String {
        let (isErased, it) = asked.count == 1 ? ("It's erased", "it") : ("They're erased", "them")
        // The samples' server is inside the app and keeps no recordings.
        let places = model.isSample || server.serverID == nil ? "this iPhone" : "this iPhone and your server"
        return "\(isErased) from \(places) after 30 days. Until then you can put \(it) back, under Recently deleted in Settings."
    }

    private func delete() {
        Task { [asked] in
            do {
                guard let deletions = model.deletions else { throw CocoaError(.fileWriteUnknown) }
                try await deletions.delete(asked)
                whenDeleted()
            } catch {
                failed = true
            }
        }
    }
}

extension View {
    /// Asks before something is deleted.
    func confirms(
        _ title: String, _ consequence: String, button: String, isPresented: Binding<Bool>, action: @escaping () -> Void
    ) -> some View {
        modifier(DeletingQuestion(title: title, consequence: consequence, button: button, isPresented: isPresented, action: action))
    }
}

/// At accessibility sizes iOS's own question is as narrow as ever and cuts the words off, while its button
/// already works. There a page asks, and its button comes after the words.
private struct DeletingQuestion: ViewModifier {
    let title: String
    let consequence: String
    let button: String
    @Binding var isPresented: Bool
    let action: () -> Void

    func body(content: Content) -> some View {
        content
            .confirmationDialog(title, isPresented: isPresented(onAPage: false), titleVisibility: .visible) {
                Button(button, role: .destructive, action: action)
            } message: {
                Text(consequence)
            }
            .sheet(isPresented: isPresented(onAPage: true)) {
                NavigationStack {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 16) {
                            Text(title).font(.pageName).accessibilityAddTraits(.isHeader)
                            Text(consequence)
                            Button(role: .destructive) {
                                isPresented = false
                                action()
                            } label: {
                                Text(button).frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                            .tint(.red)
                            .controlSize(.large)
                            .padding(.top, 8)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding()
                    }
                    .page()
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { isPresented = false } }
                    }
                }
                .dynamicTypeSize(textSize)
            }
    }

    /// The size the person chose. In a bar, where the trash can is, the environment names a smaller one,
    /// because iOS lets a bar's own words grow only so far.
    private var textSize: DynamicTypeSize { .init(UIApplication.shared.preferredContentSizeCategory) ?? .large }

    private func isPresented(onAPage: Bool) -> Binding<Bool> {
        Binding { isPresented && textSize.isAccessibilitySize == onAPage } set: { isPresented = $0 }
    }
}
