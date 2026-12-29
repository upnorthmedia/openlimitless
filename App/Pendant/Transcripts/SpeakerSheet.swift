import PendantKit
import ServerKit
import SwiftUI

/// Says who a speaker is, or who said some lines. For somebody with a name it offers what can be changed about that.
struct SpeakerSheet: View {
    let asked: AskedAbout
    let recording: Recording
    let transcript: RecordingTranscript
    let people: NamedPeople

    @Environment(\.dismiss) private var dismiss
    @State private var change = SpeakerChange()

    var body: some View {
        NavigationStack {
            Group {
                if let person = asked.speaker?.person {
                    NamedSpeaker(person: person, asked: asked, recording: recording, transcript: transcript, people: people, close: { dismiss() })
                } else {
                    WhoIsThis(
                        asked: asked, isAboutLines: asked.speaker == nil, recording: recording, transcript: transcript, people: people,
                        close: { dismiss() }
                    )
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    // Marking yourself is done at once, so there is nothing to cancel.
                    Button(asked.speaker?.person == nil ? "Cancel" : "Close") { dismiss() }.disabled(change.isRunning)
                }
            }
        }
        .environment(change)
        .presentationDetents([.medium, .large])
        // Names have to be easy to read, so the words behind them don't show through.
        .presentationBackground(Color(.page))
        .interactiveDismissDisabled(change.isRunning)
    }
}

/// Something that is being said about a speaker: whether it is on its way and what went wrong.
@MainActor @Observable
private final class SpeakerChange {
    /// What was pressed, so that the reason stands beside it.
    enum Kind { case mark, name, remove }

    private(set) var running: Kind?
    private var failed: (kind: Kind, reason: String)?

    var isRunning: Bool { running != nil }

    func problem(with kind: Kind) -> String? { failed?.kind == kind ? failed?.reason : nil }

    func forgetProblem() { failed = nil }

    /// - Parameters:
    ///   - name: the one to save, if that is what it is about.
    ///   - done: runs once the server has done it.
    func run(_ kind: Kind, name: String = "", _ work: @escaping () async throws -> Void, done: @escaping () -> Void = {}) {
        guard !isRunning else { return }
        running = kind
        failed = nil
        Task {
            do {
                try await work()
                done()
            } catch {
                failed = (kind, Self.reason(error, name: name))
            }
            running = nil
        }
    }

    private static func reason(_ error: any Error, name: String) -> String {
        switch error {
        case ServerError.refused(_, "name_taken", _):
            "Someone else is already called \(name). If they spoke here, go back and choose “Someone else spoke here”."
        case let error as ServerError where error.saysItChanged:
            "Nothing was saved, because this speaker has changed on your server. Close this and look again."
        default: error.localizedDescription
        }
    }
}

/// A name field, and the people who have one already.
private struct WhoIsThis: View {
    let asked: AskedAbout
    /// Whether it asks who said the lines, and not who the speaker is.
    let isAboutLines: Bool
    let recording: Recording
    let transcript: RecordingTranscript
    let people: NamedPeople
    let close: () -> Void

    @Environment(SpeakerChange.self) private var change
    @State private var typed = ""
    /// Whether somebody else said everything that has this name, and not only the lines.
    @State private var isAll = false
    /// The lines that keep who they have.
    @State private var without: Set<SeenLine> = []
    @State private var opened: Page?

    private enum Page { case lines, someoneElse }

    var body: some View {
        PageList {
            if isAboutLines { which }
            NameSection(
                typed: $typed, consequence: isAboutLines ? nil : "Your server also uses the name in other recordings where it hears this voice.",
                // The keyboard would also cover which lines it is about.
                isFocusedAtOnce: others.isEmpty && !(isAboutLines && (asked.lines.count > 1 || person != nil)), save: save,
                saveNobody: isAboutLines && !isAll && asked.speaker != nil ? { save(nil) } : nil
            )
            .disabled(isMissingLines)
            if !isAboutLines { RowButton { opened = .someoneElse } label: { OpensPage { Text("Someone else spoke here") } } }
            if !known.isEmpty {
                Section("People you named") {
                    ForEach(known) { person in Button(person.name) { save(person.name) }.font(.rowTitle) }
                }
                .disabled(change.isRunning || isMissingLines)
            }
        }
        .navigationDestination(item: $opened) { page in
            switch page {
            case .lines: WhichLines(lines: asked.lines, recording: recording, without: $without)
            case .someoneElse:
                WhoIsThis(asked: asked, isAboutLines: true, recording: recording, transcript: transcript, people: people, close: close)
            }
        }
        .navigationTitle("Who is this?")
        .navigationBarTitleDisplayMode(.inline)
        .onDisappear(perform: change.forgetProblem)
    }

    @ViewBuilder private var which: some View {
        let isOne = asked.lines.count == 1
        if person != nil || !isOne {
            Section {
                if let person {
                    Picker("What did someone else say?", selection: $isAll) {
                        Text(isOne ? "Only this line" : "Only these lines").foregroundStyle(Color(.words)).tag(false)
                        Text("Everything \(person.name) says in this recording").foregroundStyle(Color(.words)).tag(true)
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                if !isAll, !isOne {
                    RowButton { opened = .lines } label: {
                        OpensPage {
                            LabeledContent("Lines") {
                                Text(without.isEmpty ? "All \(asked.lines.count)" : "\(chosen.count) of \(asked.lines.count)")
                            }
                        }
                    }
                    if isMissingLines { ProblemLabel(text: "Check at least one line first.") }
                }
            } header: {
                if person != nil { Text("What did someone else say?") }
            }
            .disabled(change.isRunning)
        }
    }

    private var person: Person? { asked.speaker?.person }

    private var chosen: [SeenLine] { asked.lines.filter { !without.contains($0) } }

    private var isMissingLines: Bool { isAboutLines && !isAll && chosen.isEmpty }

    private var others: [Person] { (people.all ?? []).filter { $0.id != person?.id } }

    private var known: [Person] {
        guard let name = Person.name(from: typed) else { return others }
        return others.filter { $0.name.localizedStandardContains(name) }
    }

    /// - Parameter name: nil leaves the lines without one.
    private func save(_ name: String?) {
        change.run(.name, name: name ?? "") {
            if let name, let speaker = asked.speaker, !isAboutLines || isAll {
                try await transcript.name(speaker, name)
            } else {
                try await transcript.name(chosen, of: asked.speaker, name)
            }
        } done: { close() }
    }
}

/// The lines of one turn, to leave some of them out.
private struct WhichLines: View {
    let lines: [SeenLine]
    let recording: Recording
    @Binding var without: Set<SeenLine>

    var body: some View {
        PageList {
            ForEach(lines, id: \.self) { line in
                CheckRow(isChecked: !without.contains(line)) {
                    if without.remove(line) == nil { without.insert(line) }
                } label: {
                    Text("\(Text(recording.time(at: line.startMs)).foregroundStyle(Color(.details))) \(line.text)")
                }
            }
        }
        .navigationTitle("Lines")
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// Something that is on or off, as a checkbox.
private struct CheckRow: View {
    let isChecked: Bool
    let toggle: () -> Void
    @ViewBuilder let label: Text

    var body: some View {
        Button(action: toggle) {
            Label { label.foregroundStyle(Color(.words)) } icon: {
                // In one color, or the check is lighter than the empty box.
                Image(systemName: isChecked ? "checkmark.square.fill" : "square").symbolRenderingMode(.monochrome)
            }
        }
        // VoiceOver says whether it is on, which a button can't tell it.
        .accessibilityRepresentation { Toggle(isOn: Binding { isChecked } set: { _ in toggle() }) { label } }
    }
}

private struct ChangeName: View {
    let person: Person
    let transcript: RecordingTranscript
    let close: () -> Void

    @Environment(SpeakerChange.self) private var change
    @State private var typed: String

    init(person: Person, transcript: RecordingTranscript, close: @escaping () -> Void) {
        self.person = person
        self.transcript = transcript
        self.close = close
        _typed = State(initialValue: person.name)
    }

    var body: some View {
        PageList {
            NameSection(typed: $typed, consequence: "It changes in every recording.", isFocusedAtOnce: true) { name in
                change.run(.name, name: name) { try await transcript.rename(person, name) } done: { close() }
            }
        }
        .navigationTitle("Change name")
        .navigationBarTitleDisplayMode(.inline)
        .onDisappear(perform: change.forgetProblem)
    }
}

private struct NameSection: View {
    @Binding var typed: String
    /// What else changes with it.
    let consequence: String?
    /// The keyboard would cover the names there are to choose from.
    let isFocusedAtOnce: Bool
    let save: (String) -> Void
    /// For when nobody knows who it is, if that can be said.
    var saveNobody: (() -> Void)?

    @Environment(SpeakerChange.self) private var change
    @FocusState private var isTyping: Bool

    var body: some View {
        let name = Person.name(from: typed)
        Section {
            TextField("Name", text: $typed, prompt: .prompt("Name"))
                .textInputAutocapitalization(.words)
                .autocorrectionDisabled()
                .submitLabel(.done)
                .focused($isTyping)
                .onSubmit { if let name { save(name) } }
                .onAppear { isTyping = isFocusedAtOnce }
            if let problem = change.problem(with: .name) { ProblemLabel(text: problem) }
            Button { if let name { save(name) } } label: {
                HStack {
                    Text("Save name").font(.rowTitle)
                    if change.running == .name {
                        Spacer()
                        ProgressView()
                    }
                }
            }
            .disabled(name == nil || change.isRunning)
            if let saveNobody { Button("Leave without a name", action: saveNobody).font(.rowTitle).disabled(change.isRunning) }
        } footer: {
            if let consequence { PageNote(consequence) }
        }
    }
}

/// What can be said about somebody who has a name.
private struct NamedSpeaker: View {
    let person: Person
    let asked: AskedAbout
    let recording: Recording
    let transcript: RecordingTranscript
    let people: NamedPeople
    let close: () -> Void

    @Environment(SpeakerChange.self) private var change
    @State private var isConfirming = false
    @State private var opened: Page?

    private enum Page { case newName, someoneElse }

    var body: some View {
        PageList {
            // Until the server has said who is marked, this could only guess.
            if people.all != nil { thisIsMe }
            Section {
                RowButton { opened = .newName } label: { OpensPage { Text("Change name") } }
                RowButton { opened = .someoneElse } label: { OpensPage { Text("Someone else spoke here") } }
            }
            Section {
                Button("Remove \(person.name)", role: .destructive) { isConfirming = true }.font(.rowTitle)
                if let problem = change.problem(with: .remove) { ProblemLabel(text: problem) }
            }
        }
        .disabled(change.isRunning)
        .navigationDestination(item: $opened) { page in
            switch page {
            case .newName: ChangeName(person: person, transcript: transcript, close: close)
            case .someoneElse:
                WhoIsThis(asked: asked, isAboutLines: true, recording: recording, transcript: transcript, people: people, close: close)
            }
        }
        .navigationTitle(person.name)
        .navigationBarTitleDisplayMode(.inline)
        // Not a confirmation dialog, because iOS 26 leaves out its way back.
        .alert("Remove \(person.name)?", isPresented: $isConfirming) {
            Button("Remove \(person.name)", role: .destructive) {
                change.run(.remove) { try await transcript.remove(person) } done: { close() }
            }
            Button("Keep \(person.name)", role: .cancel) {}
        } message: {
            Text("Your server forgets this name and voice in every recording. What \(person.name) said stays, under a number such as Speaker 1.")
        }
    }

    private var thisIsMe: some View {
        let isMe = people.selfID == person.id
        let toggle = { change.run(.mark) { try await people.markSelf(isMe ? nil : person) } }
        return Section {
            CheckRow(isChecked: isMe, toggle: toggle) { Text("This is me") }
            if let problem = change.problem(with: .mark) { ProblemLabel(text: problem) }
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                // Only a server with a language model writes summaries, and only that answers questions.
                if transcript.summary != nil { PageNote("Used for questions about what you said.") }
                if !isMe, let marked = people.all?.first(where: { $0.id == people.selfID }) {
                    PageNote("You're marked as \(marked.name) now.")
                }
            }
        }
    }
}
