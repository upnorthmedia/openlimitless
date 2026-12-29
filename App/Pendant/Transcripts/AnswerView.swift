import PendantKit
import ServerKit
import SwiftUI

/// A question that was typed into the search field.
struct AskedQuestion: Hashable {
    let text: String
}

/// Offers to answer what was typed, in the band that says what a search for it found.
struct AskRow: View {
    let question: String
    let ask: () -> Void

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        Button(action: ask) {
            HStack(spacing: 10) {
                // The largest words need its width.
                if !textSize.isAccessibilitySize { Image(systemName: "questionmark.bubble").fontWeight(.semibold) }
                Text("Ask it as a question").frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold))
            }
            .font(.toDo)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(minHeight: 48)
            .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(.primary.opacity(0.5), lineWidth: 1) }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        // The words are in the field, which VoiceOver may have left.
        .accessibilityLabel("Ask it as a question, “\(question)”")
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
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 6) {
                    PageName(question.text)
                    if let notice = question.notice { Text(notice).font(.detail).foregroundStyle(.secondary) }
                }
                .fixedSize(horizontal: false, vertical: true)
                .band(top: 4)
                switch shown {
                case .answered(let claims):
                    answer(claims)
                case .needsPermission(let host):
                    QuestionPermission(host: host) {
                        server.allowQuestions(to: host)
                        attempts += 1
                    }
                    .padding(.horizontal, Grid.margin)
                    .padding(.vertical, 20)
                default:
                    whyThereIsNone
                }
            }
        }
        .beginsWithABand()
        .inkBar("Answer")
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
                Text("This can take a few minutes.").font(.small).foregroundStyle(.secondary)
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, Grid.margin)
            .padding(.top, 40)
        case .nothing:
            Notice("No answer found", detail: "Nothing in your transcripts answers this. Try asking it in other words.").onThePage()
        case .failed(let error):
            AnswerProblem(error: error) { attempts += 1 }.onThePage()
        }
    }

    @ViewBuilder private func answer(_ claims: [AskAnswer.Claim]) -> some View {
        let recordings = Dictionary(model.recordings.map { ($0.key, $0) }) { first, _ in first }
        // By their place, because a model can say the same thing twice.
        ForEach(claims.indices, id: \.self) { index in
            Text(claims[index].text)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, Grid.margin)
                .padding(.top, 20)
                .padding(.bottom, 8)
            ForEach(claims[index].citations.indices, id: \.self) { place in
                let citation = claims[index].citations[place]
                Hairline().padding(.leading, Grid.margin)
                CitationRow(citation: citation, recording: recordings[citation.recording.key])
            }
            Hairline()
        }
        Text("A language model wrote this, and it can be wrong. Press a moment to hear what was said.")
            .font(.small)
            .foregroundStyle(.secondary)
            .padding(.horizontal, Grid.margin)
            .padding(.vertical, 16)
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

    var body: some View {
        if let recording {
            NavigationLink(value: FoundRecording(recording: recording, matches: [citation.match], playsAtOnce: true)) { row }
                .buttonStyle(.plain)
                .accessibilityHint("Plays from \(time)")
        } else {
            row
        }
    }

    private var row: some View {
        Ledger {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("“\(citation.match.text)”")
                    Text(citation.recording.dayAndTime(recording)).font(.detail).foregroundStyle(.secondary)
                    if recording == nil { Text("This recording isn't on this iPhone.").font(.detail).foregroundStyle(.secondary) }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                if recording != nil {
                    Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary).accessibilityHidden(true)
                }
            }
        } lead: {
            Text(time.whole).font(.detailStrong).monospacedDigit().accessibilityLabel("At \(time)")
        }
        .font(.detail)
        .padding(.vertical, 12)
        .padding(.horizontal, Grid.margin)
        .contentShape(.rect)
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
            Notice(
                error == .notReachable ? "Server not reachable" : "Can't answer", systemImage: "exclamationmark.triangle", detail: reason
            ) {
                Button("Try again", action: tryAgain).outlinedButton()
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
