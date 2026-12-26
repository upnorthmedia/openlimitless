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
    fileprivate var problem: String?
    private var work: Task<Void, Never>?
    private var files: RecordingSharing?

    var isPreparing: Bool { work != nil }
    var progress: RecordingSharing.Progress? { files?.progress }

    /// - Parameter asksFirst: whether to say what is left out. An open recording says so itself.
    func share(_ recordings: [Recording], asksFirst: Bool, model: AppModel, server: ServerConnection, transcripts: TranscriptCache) {
        guard work == nil else { return }
        let sharing = RecordingSharing(connection: server, cache: transcripts, folder: model.sharedFolder)
        files = sharing
        work = Task {
            do {
                let files = try await sharing.files(for: recordings) { try await model.opusPackets(in: $0) }
                if Task.isCancelled {
                    files.remove()
                } else if asksFirst, files.encrypted + files.withoutWords > 0 {
                    questioned = files
                } else {
                    offered = files
                }
            } catch where Task.isCancelled {
            } catch {
                problem = error.localizedDescription
            }
            work = nil
        }
    }

    func cancel() { work?.cancel() }

    fileprivate func answer(_ files: SharedFiles, share: Bool) {
        questioned = nil
        if share { offered = files } else { files.remove() }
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

    func body(content: Content) -> some View {
        content
            .background {
                ShareSheet(files: sharing.offered) { shared in
                    sharing.offered = nil
                    if shared { whenShared() }
                }
                .accessibilityHidden(true)
            }
            .alert("Something is left out", isPresented: isPresented(\.questioned), presenting: sharing.questioned) { files in
                Button("Share anyway") { sharing.answer(files, share: true) }
                Button("Cancel", role: .cancel) { sharing.answer(files, share: false) }
            } message: {
                Text($0.leftOut)
            }
            .alert("Can't share this now", isPresented: isPresented(\.problem), presenting: sharing.problem) { _ in
                Button("Close") {}
            } message: {
                Text("Your recordings are still here. \($0)")
            }
            .onDisappear { sharing.cancel() }
    }

    private func isPresented<Value>(_ value: ReferenceWritableKeyPath<Sharing, Value?>) -> Binding<Bool> {
        Binding { sharing[keyPath: value] != nil } set: { if !$0 { sharing[keyPath: value] = nil } }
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
        guard let files, controller.presentedViewController == nil else { return }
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
