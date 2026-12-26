import ServerKit
import SwiftUI

/// The names and other words the server should know, to see, add and remove.
struct WordListView: View {
    @Environment(ServerConnection.self) private var server
    @State private var list: WordList?

    var body: some View {
        Group {
            if let list, case .ready(let words) = list.state, canChange {
                WordListEditor(list: list, words: words)
            } else {
                // Not a list, which would draw the way to the server as a row instead of a button.
                ScrollView { whyThereIsNone.frame(maxWidth: .infinity) }
                    .defaultScrollAnchor(.center, for: .alignment)
                    .background(Color(.systemGroupedBackground))
            }
        }
        .navigationTitle("Word list")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: server.isPaired ? server.serverID : nil) {
            let list = WordList(connection: server)
            self.list = list
            await list.load()
        }
    }

    /// The words of a server that was left, or that refused this iPhone, are no longer its to change.
    private var canChange: Bool {
        switch server.state {
        case .paired, .unreadable: true
        case .notPaired, .refused: false
        }
    }

    @ViewBuilder private var whyThereIsNone: some View {
        switch server.state {
        case .notPaired:
            ContentUnavailableView {
                Label("The word list needs your server", systemImage: "character.book.closed")
            } description: {
                Text("Your server makes the transcripts, and this list tells it how to spell names. Connect to it first.")
            } actions: {
                NavigationLink("Connect to server", value: SettingsPage.server).filledButton().controlSize(.large)
            }
        case .refused:
            ServerProblem(error: .deviceRefused, title: "Can't get the word list")
        case .paired, .unreadable:
            switch list?.state {
            case .unavailable(.notFound):
                ContentUnavailableView(
                    "Can't get the word list", systemImage: "exclamationmark.triangle",
                    description: Text("Your server needs an update before it can keep one.")
                )
            case .unavailable(let error):
                ServerProblem(error: error, title: "Can't get the word list")
            case nil, .loading, .ready:
                ProgressView("Opening word list")
            }
        }
    }
}

private struct WordListEditor: View {
    private struct Problem {
        let title: String
        let reason: String
    }

    let list: WordList
    let words: [String]

    @State private var typed = ""
    @State private var isAdding = false
    @State private var problem: Problem?
    @State private var editMode = EditMode.inactive
    @FocusState private var isTyping: Bool

    var body: some View {
        List {
            Section {
                if isFull { Text("The list is full. Remove a word to add another.") } else { newWord }
            } footer: {
                if !isFull { Text("Add names and other words that transcripts get wrong.") }
            }
            if !words.isEmpty {
                Section {
                    ForEach(words, id: \.self) { Text($0) }
                        .onDelete { places in places.map { words[$0] }.forEach(remove) }
                } footer: {
                    // Above the words, it would push all of them off the first screen at the largest text.
                    Text("Your server uses them for new transcripts. For an older recording, choose Transcribe again in its More menu.")
                }
            }
        }
        .toolbar {
            // Swiping a row does the same, but not everyone can.
            if !words.isEmpty { EditButton() }
        }
        .environment(\.editMode, $editMode)
        // At the largest text the keyboard would cover every word there is to remove.
        .onChange(of: editMode.isEditing) { _, isEditing in if isEditing { isTyping = false } }
        .alert(
            problem?.title ?? "", isPresented: Binding { problem != nil } set: { if !$0 { problem = nil } }, presenting: problem
        ) { _ in
            Button("Close") {}
        } message: {
            Text($0.reason)
        }
    }

    @ViewBuilder private var newWord: some View {
        TextField("Name or word", text: $typed)
            .focused($isTyping)
            .autocorrectionDisabled()
            .textInputAutocapitalization(.words)
            .onSubmit {
                // Names often come several at a time.
                isTyping = true
                if canAdd { add() }
            }
        Button(action: add) {
            HStack {
                Text("Add word").fontWeight(.semibold)
                if isAdding {
                    Spacer()
                    ProgressView()
                }
            }
        }
        .disabled(!canAdd)
        if isTooLong { ProblemLabel(text: "Use up to \(WordList.maximumLength) characters.") }
    }

    private var isFull: Bool { words.count >= WordList.maximumWords }
    private var isTooLong: Bool { WordList.tidied(typed).unicodeScalars.count > WordList.maximumLength }
    private var canAdd: Bool { !isAdding && !WordList.tidied(typed).isEmpty && !isTooLong }

    private func add() {
        let word = typed
        isAdding = true
        Task {
            // What was typed stays when it couldn't be added, and so does what was typed meanwhile.
            if await changes("Can't add “\(WordList.tidied(word))”", { try await list.add(word) }) == true, typed == word { typed = "" }
            isAdding = false
        }
    }

    private func remove(_ word: String) {
        Task { await changes("Can't remove “\(word)”") { try await list.remove(word) } }
    }

    /// - Returns: nil when it failed, which `title` then says.
    @discardableResult
    private func changes<Outcome: Sendable>(_ title: String, _ change: () async throws -> Outcome) async -> Outcome? {
        do {
            return try await change()
        } catch let error as ServerError {
            problem = Problem(title: title, reason: error.localizedDescription)
            return nil
        } catch {
            return nil // Another server took this one's place meanwhile.
        }
    }
}
