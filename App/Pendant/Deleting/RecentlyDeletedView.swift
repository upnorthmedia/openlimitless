import PendantKit
import ServerKit
import SwiftUI

/// What was deleted in the last 30 days, on any of the owner's phones or in the web app, and what still
/// holds a copy of it.
struct RecentlyDeletedView: View {
    @Environment(AppModel.self) private var model
    /// Why a press did nothing. Kept here, because the row it was in can be gone by then.
    @State private var problem: Problem?

    var body: some View {
        List {
            if let deletions = model.deletions {
                WaitingCopies(deletions: deletions)
                Section {
                    ForEach(deletions.recentlyDeleted) { DeletedRow(recording: $0, deletions: deletions, problem: $problem) }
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
        .alert(problem?.title ?? "", isPresented: Binding { problem != nil } set: { if !$0 { problem = nil } }, presenting: problem) { _ in
            Button("Close") {}
        } message: {
            Text($0.detail)
        }
        // Time may have run out for some since the app was opened, and can run out while they are shown.
        .task(id: model.deletions?.nextDeadline) {
            await model.deletions?.timeIsUp()
            guard let deadline = model.deletions?.nextDeadline else { return }
            try? await Task.sleep(for: .seconds(max(0, deadline.timeIntervalSinceNow)))
            if !Task.isCancelled { await model.deletions?.timeIsUp() }
        }
    }
}

private enum Problem {
    case tooLate, failed

    var title: String { self == .tooLate ? "Too late to put it back" : "That didn't work" }

    var detail: String {
        self == .tooLate
            ? "The 30 days are over, or someone chose Delete now."
            : "The recording is still here. Close the app and open it again, then try once more."
    }
}

/// Who still has something that was deleted, and what has to happen before it is gone.
private struct WaitingCopies: View {
    let deletions: Deletions

    var body: some View {
        if deletions.isWaitingForServer || deletions.waitingForPendant > 0 || deletions.notErasedYet > 0 {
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
                if deletions.notErasedYet > 0 {
                    let recordings = deletions.notErasedYet
                    line(
                        "Not erased yet",
                        "Something of \(recordings == 1 ? "1 recording" : "\(recordings) recordings") is still on this iPhone, because it's in use or couldn't be removed. The app tries again whenever you open it.",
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
    @Binding var problem: Problem?

    @Environment(\.dynamicTypeSize) private var textSize
    /// What the question is about. Someone can delete more beside it on another phone while it is open.
    @State private var asked: DeletedRecording?
    @State private var isConfirming = false
    @State private var isBusy = false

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
                Button("Delete now", role: .destructive) {
                    asked = recording
                    isConfirming = true
                }
                    .accessibilityLabel("Delete now \(title)")
                    .accessibilityInputLabels(["Delete now"])
                    // iOS 18 asks at the bottom of the screen, away from the row, so the words name the recording.
                    .confirms(
                        "Delete this recording now?", "\(title)\nNobody can put it back after this.", button: "Delete now",
                        isPresented: $isConfirming
                    ) { [asked] in
                        if let asked { change { try await deletions.deleteNow(asked) } }
                    }
            }
            .fontWeight(.semibold)
            // Otherwise a press anywhere in the row presses both.
            .buttonStyle(.borderless)
            .disabled(isBusy)
        }
        .padding(.vertical, 4)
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
            do { try await change() } catch { problem = error is PageStore.TooLate ? .tooLate : .failed }
            isBusy = false
        }
    }
}
