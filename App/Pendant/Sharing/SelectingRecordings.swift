import PendantKit
import ServerKit
import SwiftUI

/// Which recordings are being picked to share or delete, if any are.
@MainActor @Observable
final class Selecting {
    var editMode = EditMode.inactive
    var picked: Set<Recording.ID> = []

    var isOn: Bool { editMode.isEditing }

    func start() {
        // The list also picks a recording that is only opened, and it would be shared unasked.
        picked = []
        withAnimation { editMode = .active }
    }

    func stop() {
        withAnimation { editMode = .inactive }
        picked = []
    }
}

extension View {
    /// Lets several recordings be picked in this list, and shared or deleted. The bar for it takes the menu's place.
    func selects(_ selecting: Selecting, from recordings: [Recording]) -> some View {
        modifier(SelectingBar(selecting: selecting, recordings: recordings))
    }
}

/// A day's name, and at the end of the first one's line the way to pick recordings.
struct DayTitle: View {
    let title: String
    /// Nil on every day but the first.
    let selecting: Selecting?

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            SectionTitle(title)
            if let selecting, !selecting.isOn {
                Spacer()
                Button { selecting.start() } label: {
                    Text("Select")
                        .font(.body.weight(.semibold))
                        .textCase(nil)
                        .fixedSize()
                        // A finger needs 44 pt, which would push the first day down.
                        .padding(12)
                        .contentShape(.rect)
                }
                .padding(-12)
                .accessibilityLabel("Select recordings")
            }
        }
    }
}

private struct SelectingBar: ViewModifier {
    @Bindable var selecting: Selecting
    let recordings: [Recording]

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @Environment(\.transcripts) private var transcripts
    @Environment(\.colorScheme) private var colorScheme
    @State private var sharing = Sharing()

    func body(content: Content) -> some View {
        content
            .environment(\.editMode, $selecting.editMode)
            // iOS draws the check on a picked row in white, which can't be seen on the dark mode accent.
            .tint(selecting.isOn && colorScheme == .dark ? Color(.systemGray2) : Color(.accent))
            .toolbar(selecting.isOn ? .hidden : .automatic, for: .tabBar)
            .toolbar {
                if selecting.isOn {
                    ToolbarItem(placement: .bottomBar) {
                        Button("Cancel") {
                            sharing.cancel()
                            selecting.stop()
                        }
                    }
                    if #available(iOS 26, *) { ToolbarSpacer(.fixed, placement: .bottomBar) }
                    ToolbarItem(placement: statusPlacement) {
                        Text(status).font(.subheadline).monospacedDigit().fixedSize()
                            // iOS 26 draws glass around it, close to the words.
                            .padding(.horizontal, 12)
                    }
                    if #available(iOS 26, *) { ToolbarSpacer(.flexible, placement: .bottomBar) }
                    // The progress is longer than the count and needs the room.
                    if !sharing.isPreparing {
                        ToolbarItem(placement: .bottomBar) {
                            DeleteButton(recordings: picked) { selecting.stop() }.disabled(picked.isEmpty)
                        }
                    }
                    ToolbarItem(placement: .bottomBar) {
                        Button("Share", systemImage: "square.and.arrow.up") {
                            sharing.share(picked, asksFirst: true, model: model, server: server, transcripts: transcripts)
                        }
                        .disabled(picked.isEmpty || sharing.isPreparing)
                    }
                }
            }
            .presents(sharing) { selecting.stop() }
    }

    /// Beside Cancel on iOS 26. In the bar's middle, its glass would run together with that of the symbols,
    /// which take more room than Cancel.
    private var statusPlacement: ToolbarItemPlacement {
        if #available(iOS 26, *) { .bottomBar } else { .status }
    }

    /// In the list's order. One that a sync has joined with another since is no longer there.
    private var picked: [Recording] { recordings.filter { selecting.picked.contains($0.id) } }

    private var status: String {
        if let progress = sharing.progress { return "Preparing \(progress.done + 1) of \(progress.total)" }
        return "\(picked.count) selected"
    }
}
