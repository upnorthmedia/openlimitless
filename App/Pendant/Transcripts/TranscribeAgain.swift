import ServerKit
import SwiftUI

extension View {
    /// Puts a menu at the end of a recording's bar, for what is done with one once in a while.
    /// - Parameter transcript: nil without a server.
    /// - Parameter correct: lets somebody correct words. Nil when that can't be done.
    func offersMore(with transcript: RecordingTranscript?, correct: (() -> Void)? = nil, isHidden: Bool = false) -> some View {
        modifier(MoreMenu(transcript: transcript, correct: correct, isHidden: isHidden))
    }
}

private struct MoreMenu: ViewModifier {
    let transcript: RecordingTranscript?
    let correct: (() -> Void)?
    let isHidden: Bool

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @State private var isConfirming = false
    @State private var problem: String?

    func body(content: Content) -> some View {
        content
            .toolbar {
                // The samples' transcripts are written in advance, so there is no engine to make another.
                if !isHidden, correct != nil || !model.isSample {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu("More", systemImage: "ellipsis") {
                            if let correct { Button("Correct words", systemImage: "pencil", action: correct) }
                            if !model.isSample { transcribeAgain }
                        }
                    }
                }
            }
            .alert("Transcribe again?", isPresented: $isConfirming) {
                Button("Transcribe again", action: ask)
                Button("Cancel", role: .cancel) {}
            } message: {
                // The largest text shows only the start before you scroll.
                Text("This transcript stays until the new one is ready. The new one uses your word list as it is now.\(madeWith)")
            }
            .saysWhyItCannotTranscribe($problem)
    }

    private var transcribeAgain: some View {
        Button { if replacesWords { isConfirming = true } else { ask() } } label: {
            Text("Transcribe again")
            if let obstacle { Text(obstacle) }
            Image(systemName: "arrow.clockwise")
        }
        .disabled(!canAsk)
        // A menu keeps its second line out of the label that VoiceOver reads.
        .accessibilityLabel(obstacle.map { "Transcribe again, \($0)" } ?? "Transcribe again")
    }

    /// Which engine runs next is the server's setting, and only the one that made this transcript is known here.
    private var madeWith: String {
        if case .ready(let words) = transcript?.state, let engine = words.engine { " This one was made with \(engine)." } else { "" }
    }

    /// After the server gave up on a recording there is nothing to ask about, as with "Try again" on its page.
    private var replacesWords: Bool {
        if case .failed = transcript?.state { false } else { true }
    }

    private func ask() {
        guard let transcript else { return }
        Task { problem = await transcript.problemAskingAgain() }
    }

    private var canAsk: Bool {
        guard server.isPaired, let transcript, !transcript.isAskingAgain else { return false }
        return switch transcript.state {
        case .ready(let words): !words.isBeingReplaced
        case .failed: true
        case .loading, .notReady, .unavailable: false
        }
    }

    /// Said in the menu, where the button can't be pressed.
    private var obstacle: String? {
        switch server.state {
        case .notPaired, .refused: "Connect to your server first"
        case .unreadable: nil
        case .paired:
            switch transcript?.state {
            case .ready(let words) where words.isBeingReplaced: "A new transcript is on its way"
            case .notReady: "The first transcript isn't ready yet"
            default: nil
            }
        }
    }
}

/// Where the words would be, after the server gave up on them. Nothing is replaced, so it asks nothing first.
struct TryTranscribingAgain: View {
    let transcript: RecordingTranscript

    @State private var problem: String?

    var body: some View {
        Button("Try again") { Task { problem = await transcript.problemAskingAgain() } }
            .fontWeight(.semibold)
            .disabled(transcript.isAskingAgain)
            .saysWhyItCannotTranscribe($problem)
    }
}

private extension RecordingTranscript {
    /// - Returns: what went wrong, for people, or nil.
    func problemAskingAgain() async -> String? {
        do {
            try await askAgain()
            return nil
        } catch ServerError.notFound {
            return "Your server doesn't have this recording, or it needs an update to do this."
        } catch let error as ServerError {
            return error.localizedDescription
        } catch {
            return nil // Cancelled.
        }
    }
}

private extension View {
    func saysWhyItCannotTranscribe(_ problem: Binding<String?>) -> some View {
        alert(
            "Can't transcribe this again",
            isPresented: Binding { problem.wrappedValue != nil } set: { if !$0 { problem.wrappedValue = nil } },
            presenting: problem.wrappedValue
        ) { _ in
            Button("Close") {}
        } message: {
            Text($0)
        }
    }
}
