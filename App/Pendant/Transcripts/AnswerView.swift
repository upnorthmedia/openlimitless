import PendantKit
import ServerKit
import SwiftUI

/// A question that was typed into the search field.
struct AskedQuestion: Hashable {
    let text: String
}

/// Offers to answer what was typed, above the recordings that a search for it found.
struct AskRow: View {
    let question: String

    var body: some View {
        Section {
            NavigationLink(value: AskedQuestion(text: question)) {
                IconColumn { Text("Ask “\(question)”") } icon: { Image(systemName: "questionmark.bubble") }
            }
        }
    }
}

/// The answer to a question, each part with the moments it was said, or why there is none.
struct AnswerView: View {
    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @Environment(Extras.self) private var extras
    @Environment(\.scenePhase) private var scenePhase
    @State private var question: RecordingQuestion
    @State private var attempts = 1

    init(asked: AskedQuestion) { _question = State(initialValue: RecordingQuestion(asked.text)) }

    private struct Attempt: Equatable {
        let number: Int
        let serverID: String?
    }

    var body: some View {
        List {
            switch shown {
            case .answered(let claims):
                answer(claims)
            case .needsPermission(let host):
                Section {
                    QuestionPermission(host: host) {
                        server.allowQuestions(to: host)
                        attempts += 1
                    }
                } header: {
                    SectionTitle(question.text)
                }
            default:
                Section { whyThereIsNone.listRowBackground(Color.clear) } header: { AnswerHeader(question: question) }
            }
        }
        .navigationTitle("Answer")
        .navigationBarTitleDisplayMode(.inline)
        // Runs again whenever the page comes back into sight.
        .task(id: Attempt(number: attempts, serverID: server.serverID)) { question.ask(on: server) }
        .onChange(of: scenePhase) {
            // iOS cuts the connection off when the app is out of sight for more than a few seconds.
            if scenePhase == .active, question.state == .failed(.notReachable) { attempts += 1 }
        }
        .onChange(of: shown) { old, new in
            switch new {
            // Part of it went, because a recording was deleted.
            case .answered where old.isAnswered: break
            case .answered: extras.lock.announce("Answer ready")
            case .nothing: extras.lock.announce("No answer found")
            case .needsPermission(let host): extras.lock.announce("Send your questions to \(host)?")
            case .asking, .failed: break
            }
        }
    }

    /// Without what rests on a recording that has been deleted since, whose words the text repeats.
    private var shown: RecordingQuestion.State {
        guard case .answered(let claims) = question.state else { return question.state }
        let left = claims.filter { !$0.citations.contains { $0.recording.isDeleted(model.hidden) } }
        return left.isEmpty ? .nothing : .answered(left)
    }

    @ViewBuilder private var whyThereIsNone: some View {
        switch shown {
        case .answered, .needsPermission: EmptyView()
        case .asking:
            VStack(spacing: 8) {
                ProgressView("Looking through your transcripts")
                Text("This can take a few minutes.").font(.footnote).foregroundStyle(.secondary)
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
        case .nothing:
            ContentUnavailableView(
                "No answer found", systemImage: "questionmark.bubble",
                description: Text("Nothing in your transcripts answers this. Try asking it in other words.")
            )
        case .failed(let error):
            AnswerProblem(error: error) { attempts += 1 }
        }
    }

    private func answer(_ claims: [AskAnswer.Claim]) -> some View {
        let recordings = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
        // By their place, because a model can say the same thing twice.
        return ForEach(claims.indices, id: \.self) { index in
            Section {
                Text(claims[index].text)
                ForEach(claims[index].citations.indices, id: \.self) { place in
                    let citation = claims[index].citations[place]
                    CitationRow(citation: citation, recording: recordings[citation.recording.key])
                }
            } header: {
                if index == claims.startIndex { AnswerHeader(question: question) }
            } footer: {
                if index == claims.endIndex - 1 {
                    Text("A language model wrote this, and it can be wrong. Press a moment to hear what was said.")
                }
            }
        }
    }
}

/// The question, and under it what the server has to say about how it looked for the answer.
private struct AnswerHeader: View {
    let question: RecordingQuestion

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionTitle(question.text)
            // The color, the case and the spacing are a list's own, which are for headings.
            if let notice = question.notice { Text(notice).font(.subheadline).foregroundStyle(Color(.label)).textCase(nil) }
        }
        .padding(.bottom, question.notice == nil ? 0 : 8)
    }
}

private extension RecordingQuestion.State {
    var isAnswered: Bool { if case .answered = self { true } else { false } }
}

/// A moment that a part of the answer is based on. Pressing it plays the recording from there.
private struct CitationRow: View {
    let citation: AskAnswer.Citation
    /// Nil when only the server has it.
    let recording: Recording?

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        if let recording {
            NavigationLink(value: FoundRecording(recording: recording, matches: [citation.match], playsAtOnce: true)) { label }
                .accessibilityHint("Plays from \(time)")
        } else {
            label
        }
    }

    private var label: some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 10))
        return layout {
            Text(time).monospacedDigit().foregroundStyle(.secondary).accessibilityLabel("At \(time)")
            VStack(alignment: .leading, spacing: 4) {
                Text("“\(citation.match.text)”")
                Text(citation.recording.dayAndTime(recording)).foregroundStyle(.secondary)
                if recording == nil { Text("This recording isn't on this iPhone.").foregroundStyle(.secondary) }
            }
        }
        .font(.subheadline)
        .accessibilityElement(children: .combine)
    }

    private var time: String {
        citation.recording.time(at: citation.match.startMs, saidAt: citation.match.saidAt, in: recording)
    }
}

private struct AnswerProblem: View {
    let error: ServerError
    let tryAgain: () -> Void

    var body: some View {
        if error == .deviceRefused {
            ServerProblem(error: error, title: "Can't answer")
        } else {
            ContentUnavailableView {
                Label(error == .notReachable ? "Server not reachable" : "Can't answer", systemImage: "exclamationmark.triangle")
            } description: {
                Text(reason)
            } actions: {
                Button("Try again", action: tryAgain).fontWeight(.semibold)
            }
        }
    }

    private var reason: String {
        switch error {
        case .notReachable: "Check that it's running and that this iPhone can reach its network."
        // The server writes these for people.
        case .refused(status: 424, _, let message): message
        default: error.localizedDescription
        }
    }
}
