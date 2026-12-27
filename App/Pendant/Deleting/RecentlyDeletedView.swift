import PendantKit
import ServerKit
import SwiftUI

/// What was deleted in the last 30 days, on any of the owner's phones or in the web app, and what still
/// holds a copy of it.
struct RecentlyDeletedView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        List {
            if let deletions = model.deletions {
                WaitingCopies(deletions: deletions)
                Section {
                    ForEach(deletions.recentlyDeleted) { DeletedRow(recording: $0, deletions: deletions) }
                }
                if deletions.recentlyDeleted.isEmpty {
                    MiddleOfPage {
                        ContentUnavailableView(
                            "Nothing to put back", systemImage: "trash",
                            description: Text("Recordings you delete stay here for 30 days.")
                        )
                    }
                }
            }
        }
        .measuresPage()
        .navigationTitle("Recently deleted")
        .navigationBarTitleDisplayMode(.inline)
        // Time may have run out for some since the app was opened.
        .task { await model.deletions?.tidy() }
    }
}

/// Who still has something that was deleted, and what has to happen before it is gone.
private struct WaitingCopies: View {
    let deletions: Deletions

    var body: some View {
        if deletions.isWaitingForServer || deletions.waitingForPendant > 0 {
            Section {
                if deletions.isWaitingForServer {
                    if deletions.serverIsTooOld {
                        line("Your server can't delete yet", "It keeps what you delete here until you upgrade it.", "exclamationmark.triangle")
                    } else {
                        line("Waiting for your server", "What you deleted or put back here changes there as soon as it answers.", "clock")
                    }
                }
                if deletions.waitingForPendant > 0 {
                    let recordings = deletions.waitingForPendant
                    line(
                        "Waiting for your pendant",
                        recordings == 1
                            ? "1 recording is still on this iPhone. It's erased once your pendant has synced and cleared its copy."
                            : "\(recordings) recordings are still on this iPhone. They're erased once your pendant has synced and cleared its copies.",
                        "clock"
                    )
                }
            }
        }
    }

    private func line(_ title: String, _ detail: String, _ systemImage: String) -> some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(detail).font(.subheadline)
            }
        } icon: {
            Image(systemName: systemImage)
        }
        .accessibilityElement(children: .combine)
    }
}

private struct DeletedRow: View {
    let recording: DeletedRecording
    let deletions: Deletions

    @Environment(ServerConnection.self) private var server
    @Environment(\.dynamicTypeSize) private var textSize
    @State private var isConfirming = false
    @State private var isBusy = false
    @State private var failed = false

    var body: some View {
        let beside = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline).fixedSize(horizontal: false, vertical: true)
                beside {
                    if recording.duration > 0 {
                        Text(Recording.text(for: recording.duration)).monospacedDigit()
                    } else {
                        Label("Encrypted", systemImage: "lock")
                    }
                    if !textSize.isAccessibilitySize { Spacer() }
                    // Turns over while the app stays open. Its own date is the minute's start, before
                    // what was deleted just now.
                    TimelineView(.everyMinute) { _ in Text(timeLeft(at: .now)) }
                }
                .font(.subheadline)
                .foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
            let buttons = textSize.isAccessibilitySize
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
                : AnyLayout(HStackLayout(spacing: 24))
            buttons {
                Button("Put back") { change { try await deletions.putBack(recording) } }
                    .accessibilityLabel("Put back \(title)")
                    .accessibilityInputLabels(["Put back"])
                Button("Delete now", role: .destructive) { isConfirming = true }
                    .accessibilityLabel("Delete now \(title)")
                    .accessibilityInputLabels(["Delete now"])
                    .confirmationDialog("Delete this recording now?", isPresented: $isConfirming, titleVisibility: .visible) {
                        Button("Delete now", role: .destructive) { change { try await deletions.deleteNow(recording) } }
                    } message: {
                        // iOS 18 asks at the bottom of the screen, away from the row.
                        Text("\(title)\nNobody can put it back after this.")
                    }
            }
            .fontWeight(.semibold)
            // Otherwise a press anywhere in the row presses both.
            .buttonStyle(.borderless)
            .disabled(isBusy)
        }
        .padding(.vertical, 4)
        .alert("That didn't work", isPresented: $failed) {
            Button("Close") {}
        } message: {
            Text("The recording is still here. Close the app and open it again, then try once more.")
        }
    }

    private var title: String {
        guard let start = recording.startedAt else { return "Date unknown" }
        return "\(start.dayTitle), \(start.formatted(date: .omitted, time: .shortened))"
    }

    private func timeLeft(at now: Date) -> String {
        let days = Int((recording.eraseAfter.timeIntervalSince(now) / (24 * 60 * 60)).rounded(.up))
        return days <= 1 ? "Erased within a day" : "Erased in \(days) days"
    }

    private func change(_ change: @escaping () async throws -> Void) {
        isBusy = true
        Task {
            do { try await change() } catch { failed = true }
            isBusy = false
        }
    }
}
