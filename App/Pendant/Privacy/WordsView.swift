import ServerKit
import SwiftUI

/// Who the server gives the words of the transcripts to: a language model, and tools such as Claude.
struct WordsView: View {
    @Environment(ServerConnection.self) private var server

    var body: some View {
        List {
            if case .paired(let pairing) = server.state {
                if case .failed(let error) = server.reach {
                    Section {
                        ProblemLabel(text: error == .notReachable ? "Server not reachable" : error.localizedDescription)
                        if pairing.languageModel != nil { Text("This is what it said last.").font(.subheadline) }
                    }
                }
                if let languageModel = pairing.languageModel, let tools = pairing.tools {
                    LanguageModelSection(model: languageModel, allowsQuestions: pairing.questionsHost == languageModel.host)
                    ToolsSection(tools: tools)
                } else if server.reach == .reachable {
                    ProblemLabel(text: ServerError.doesNotSayWhoGetsWords.localizedDescription)
                }
            }
        }
        .navigationTitle("Who gets your words")
        .navigationBarTitleDisplayMode(.inline)
        .task { await server.check() }
        .refreshable { await server.check() }
    }
}

private struct LanguageModelSection: View {
    let model: LanguageModel
    let allowsQuestions: Bool

    @Environment(ServerConnection.self) private var server
    @State private var isNotSaved = false

    var body: some View {
        Section {
            switch model.provider {
            case .hosted:
                let host = model.host ?? ""
                VStack(alignment: .leading, spacing: 4) {
                    HostName(host).font(.headline)
                    Text("Your server sends the words of every transcript to the company behind this address, to make titles, summaries and recaps. Your server's own settings do that, so this iPhone can't stop it.")
                        .font(.subheadline)
                }
                Toggle("Send my questions too", isOn: Binding { allowsQuestions } set: { change(to: $0, host: host) })
                if isNotSaved { ProblemLabel(text: "This iPhone couldn't save that. Try again.") }
            case .local:
                VStack(alignment: .leading, spacing: 4) {
                    Text("On your own computers").font(.headline)
                    Text("Your server's language model runs there, so no company gets the words from it.").font(.subheadline)
                }
            case .none:
                VStack(alignment: .leading, spacing: 4) {
                    Text("None").font(.headline)
                    Text("Your server has no language model, so it sends the words to no company.").font(.subheadline)
                }
            }
        } header: {
            SectionTitle("Language model")
        } footer: {
            if model.provider == .hosted {
                Note("Each question is sent with the lines that may answer it and the names you gave their speakers. Audio is never sent.")
            }
        }
    }

    private func change(to allows: Bool, host: String) {
        isNotSaved = false
        guard !allows else { return server.allowQuestions(to: host) }
        do {
            try server.stopQuestions()
        } catch {
            isNotSaved = true
        }
    }
}

private struct ToolsSection: View {
    let tools: [ServerTool]

    var body: some View {
        Section {
            // By their place, because two can have the same name.
            ForEach(tools.indices, id: \.self) { Text(tools[$0].name) }
            if tools.isEmpty { Text("None") }
        } header: {
            SectionTitle("Tools")
        } footer: {
            Note(tools.isEmpty
                ? "A tool such as Claude can read your transcripts only after you make a token for it on your server."
                : "Each can read every transcript, its summary and the names of speakers. What it reads goes to the company that runs its model. To stop one, take back the token you made for it on your server.")
        }
    }
}

/// What a switch or a tool does. It is here only, so it isn't gray as a list's other footers are.
private struct Note: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View { Text(text).font(.subheadline).foregroundStyle(Color(.label)) }
}
