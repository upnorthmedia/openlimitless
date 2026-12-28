import PendantKit
import ServerKit
import SwiftUI

/// One screen's share, from the button to the system's sheet and until the files are gone again.
@MainActor @Observable
final class Sharing {
    /// The files to show the sheet for.
    fileprivate(set) var offered: SharedFiles?
    /// Files that lack something, until the person says to share them anyway.
    fileprivate var questioned: SharedFiles?
    fileprivate var shareFailed = false
    private var work: Task<Void, Never>?
    private var files: RecordingSharing?
    private var preparing: [Recording] = []

    var isPreparing: Bool { work != nil }
    var progress: RecordingSharing.Progress? { files?.progress }

    /// - Parameter asksFirst: whether to say what is left out. An open recording says so itself.
    func share(_ recordings: [Recording], asksFirst: Bool, model: AppModel, server: ServerConnection, transcripts: TranscriptCache) {
        guard work == nil else { return }
        let sharing = RecordingSharing(
            connection: server, cache: transcripts, hidden: { [model] in model.hidden }, copies: model.copies
        )
        preparing = recordings
        files = sharing
        work = Task {
            do {
                let files = try await sharing.files(for: recordings) { try await model.opusPackets(in: $0) }
                // Something can be deleted between the last look at the files and this.
                if Task.isCancelled || !files.canBeShared(without: model.hidden) {
                    files.remove()
                } else if asksFirst, files.encrypted + files.withoutWords > 0 {
                    questioned = files
                } else {
                    offered = files
                }
            } catch where Task.isCancelled || error is RecordingSharing.Deleted {
            } catch {
                shareFailed = true
            }
            work = nil
        }
    }

    func cancel() { work?.cancel() }

    /// Takes back what holds a deleted recording and wasn't given to anything yet.
    fileprivate func takeBack(_ deleted: DeletedPages) {
        if preparing.contains(where: { deleted.overlap($0.pages, from: $0.source) }) { cancel() }
        if let files = questioned, !files.canBeShared(without: deleted) {
            questioned = nil
            files.remove()
        }
        if let files = offered, !files.canBeShared(without: deleted) {
            offered = nil
            files.remove()
        }
    }

    /// SwiftUI ends the question when a button is pressed. It can do so before the button's action runs, so
    /// the files go a moment later.
    fileprivate func endQuestion() {
        guard let files = questioned else { return }
        questioned = nil
        Task { if offered?.id != files.id { files.remove() } }
    }

    fileprivate func answer(_ files: SharedFiles, share: Bool, without deleted: DeletedPages) {
        questioned = nil
        if share, files.canBeShared(without: deleted) { offered = files } else { files.remove() }
    }
}

extension View {
    /// Shows what a share has to ask or say, and then the system's sheet.
    ///
    /// - Parameter whenShared: runs when something was done with the files, not when the sheet was only closed.
    func presents(_ sharing: Sharing, whenShared: @escaping () -> Void = {}) -> some View {
        modifier(SharePresentation(sharing: sharing, whenShared: whenShared))
    }
}

private struct SharePresentation: ViewModifier {
    @Bindable var sharing: Sharing
    let whenShared: () -> Void

    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        content
            .onChange(of: model.hidden) { sharing.takeBack(model.hidden) }
            .background {
                ShareSheet(files: sharing.offered) { shared in
                    sharing.offered = nil
                    if shared { whenShared() }
                }
                .accessibilityHidden(true)
            }
            .alert("Something is left out", isPresented: isAsking, presenting: sharing.questioned) { files in
                Button("Share anyway") { sharing.answer(files, share: true, without: model.hidden) }
                Button("Cancel", role: .cancel) { sharing.answer(files, share: false, without: model.hidden) }
            } message: {
                Text($0.leftOut)
            }
            .alert("Can't share this now", isPresented: $sharing.shareFailed) {
                Button("Close") {}
            } message: {
                Text("Your recordings are still here. Reopen the app, then try sharing again.")
            }
            .onDisappear { sharing.cancel() }
    }

    private var isAsking: Binding<Bool> {
        Binding { sharing.questioned != nil } set: { if !$0 { sharing.endQuestion() } }
    }
}

extension SharedFiles {
    /// "Part of 2 recordings is encrypted. 1 recording has no transcript yet."
    fileprivate var leftOut: String {
        var sentences: [String] = []
        if encrypted > 0 { sentences.append("Part of \(encrypted == 1 ? "1 recording" : "\(encrypted) recordings") is encrypted.") }
        if withoutWords > 0 {
            let which = withoutWords == 1 ? "1 recording goes" : "\(withoutWords) recordings go"
            sentences.append(serverProblem == nil
                ? "\(which) without a transcript, because your server hasn't made one."
                : "\(which) without a transcript, because your server didn't give one.")
        }
        return sentences.joined(separator: " ")
    }
}

/// The system's share sheet. SwiftUI's `ShareLink` doesn't say when it is done with the files.
private struct ShareSheet: UIViewControllerRepresentable {
    let files: SharedFiles?
    let whenClosed: (_ shared: Bool) -> Void

    func makeUIViewController(context: Context) -> UIViewController { UIViewController() }

    func updateUIViewController(_ controller: UIViewController, context: Context) {
        let shown = controller.presentedViewController
        guard let files else {
            // The files were taken back while it was open. When it closes by itself it is on its way out.
            // `presentedViewController` also names what a page further up shows, such as a question.
            if let shown = shown as? UIActivityViewController, !shown.isBeingDismissed { shown.dismiss(animated: true) }
            return
        }
        guard shown == nil else { return }
        let sheet = UIActivityViewController(activityItems: files.urls, applicationActivities: nil)
        sheet.completionWithItemsHandler = { activity, completed, _, _ in
            // Leaving one app's form goes back to the sheet, which still needs the files.
            guard completed || activity == nil else { return }
            files.remove()
            whenClosed(completed)
        }
        controller.present(sheet, animated: true)
    }
}
