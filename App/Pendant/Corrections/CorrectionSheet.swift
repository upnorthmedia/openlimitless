import ServerKit
import SwiftUI

/// A line or a title to write again.
struct CorrectionSheet: View {
    let opened: Correcting.Opened
    let correcting: Correcting

    @Environment(\.dismiss) private var dismiss
    @State private var text: String
    @State private var selection: TextSelection?
    /// What is on its way to the server. Words typed after it would be lost when the sheet closes.
    @State private var saving: String?
    @FocusState private var isTyping: Bool

    init(opened: Correcting.Opened, correcting: Correcting) {
        self.opened = opened
        self.correcting = correcting
        _text = State(initialValue: opened.text)
    }

    var body: some View {
        let isSaving = saving != nil || correcting.changing != nil
        NavigationStack {
            PageList {
                Section {
                    TextField(opened.fieldLabel, text: $text, selection: $selection, prompt: .prompt(opened.fieldLabel), axis: .vertical)
                        .focused($isTyping)
                        // It knows no names, and would put the wrong word back.
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .onChange(of: text) { old, new in
                            if let saving {
                                if new != saving { text = saving }
                                return
                            }
                            let typed = Correcting.typed(new, after: old, in: opened)
                            if typed.text != new { text = typed.text }
                            if typed.isDone { save() }
                        }
                    if let now = correcting.changedTo {
                        ProblemLabel(text: "This has changed on your server. It now says “\(now)”. Save to replace that, or cancel to keep it.")
                    } else if let error = correcting.problem(with: opened.id), error.saysItChanged {
                        ProblemLabel(text: "Your server can't find this any more, so nothing was saved. Copy your words before you cancel.")
                    } else {
                        WhyNot(error: correcting.problem(with: opened.id))
                    }
                    Button(action: save) {
                        HStack {
                            Text(opened.verb).font(.rowTitle)
                            if isSaving {
                                Spacer()
                                ProgressView()
                            }
                        }
                    }
                    .disabled(isSaving || Correcting.tidied(text).isEmpty)
                } footer: {
                    if let before { PageNote(before) }
                }
            }
            .navigationTitle(opened.pageTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(isSaving)
                }
            }
        }
        .presentationDetents([.medium, .large])
        // The words have to be easy to read, so those behind them don't show through.
        .presentationBackground(Color(.page))
        // A swipe would lose what was typed.
        .interactiveDismissDisabled(isSaving || text != opened.text)
        .onAppear { isTyping = true }
        .onChange(of: isTyping) {
            if isTyping, text == opened.text, let word = opened.word { selection = TextSelection(range: word) }
        }
        .onDisappear(perform: correcting.forgetProblem)
    }

    /// The whole of what was there first. The page behind names only the words that were wrong.
    private var before: String? {
        switch correcting.opened ?? opened {
        case .title: correcting.writtenTitle.map { "Your server wrote “\($0)”" }
        case .line(let line, _, _): line.heard.map { "Your server heard “\($0)”" }
        }
    }

    private func save() {
        guard saving == nil, !Correcting.tidied(text).isEmpty else { return }
        saving = text
        Task {
            if await correcting.save(text) { dismiss() } else { saving = nil }
        }
    }
}

private extension Correcting.Opened {
    var text: String {
        switch self {
        case .title(let title, _): title
        case .line(let line, _, _): line.text
        }
    }

    /// What was pressed, to type over.
    var word: Range<String.Index>? {
        switch self {
        case .title(let title, _): title.startIndex..<title.endIndex
        case .line(let line, _, let word): word.flatMap(line.spelling(ofWord:))
        }
    }

    var isTitle: Bool { id == .title }
    var pageTitle: String { isTitle ? "Correct title" : "Correct words" }
    var fieldLabel: String { isTitle ? "Title" : "What was said" }
    var verb: String { isTitle ? "Save title" : "Save words" }
}
