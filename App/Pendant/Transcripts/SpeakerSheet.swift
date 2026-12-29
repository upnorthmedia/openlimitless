import ServerKit
import SwiftUI

/// Says who a speaker is. For somebody with a name it offers what can be changed about that.
struct SpeakerSheet: View {
    let speaker: Transcript.Speaker
    let transcript: RecordingTranscript
    let people: NamedPeople

    @Environment(\.dismiss) private var dismiss
    @State private var change = SpeakerChange()

    var body: some View {
        NavigationStack {
            Group {
                if let person = speaker.person {
                    NamedSpeaker(person: person, speaker: speaker, transcript: transcript, people: people, close: { dismiss() })
                } else {
                    WhoIsThis(
                        speaker: speaker, transcript: transcript, people: people,
                        consequence: "Your server also uses the name in other recordings where it hears this voice.",
                        close: { dismiss() }
                    )
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    // Marking yourself is done at once, so there is nothing to cancel.
                    Button(speaker.person == nil ? "Cancel" : "Close") { dismiss() }.disabled(change.isRunning)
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
        case ServerError.notFound:
            "Nothing was saved, because this speaker has changed on your server. Close this and look again."
        default: error.localizedDescription
        }
    }
}

/// A name field, and the people who have one already.
private struct WhoIsThis: View {
    let speaker: Transcript.Speaker
    let transcript: RecordingTranscript
    let people: NamedPeople
    /// What else changes with it.
    let consequence: String
    let close: () -> Void

    @Environment(SpeakerChange.self) private var change
    @State private var typed = ""

    var body: some View {
        PageList {
            NameSection(typed: $typed, consequence: consequence, isFocusedAtOnce: others.isEmpty, save: save)
            if !known.isEmpty {
                Section("People you named") {
                    ForEach(known) { person in Button(person.name) { save(person.name) }.font(.rowTitle) }
                }
                .disabled(change.isRunning)
            }
        }
        .navigationTitle("Who is this?")
        .navigationBarTitleDisplayMode(.inline)
        .onDisappear(perform: change.forgetProblem)
    }

    private var others: [Person] { (people.all ?? []).filter { $0.id != speaker.person?.id } }

    private var known: [Person] {
        guard let name = Person.name(from: typed) else { return others }
        return others.filter { $0.name.localizedStandardContains(name) }
    }

    private func save(_ name: String) {
        change.run(.name, name: name) { try await transcript.name(speaker, name) } done: { close() }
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
    let consequence: String
    /// The keyboard would cover the names there are to choose from.
    let isFocusedAtOnce: Bool
    let save: (String) -> Void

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
        } footer: {
            PageNote(consequence)
        }
    }
}

/// What can be said about somebody who has a name.
private struct NamedSpeaker: View {
    let person: Person
    let speaker: Transcript.Speaker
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
                WhoIsThis(
                    speaker: speaker, transcript: transcript, people: people,
                    consequence: "It changes in this recording only.", close: close
                )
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
            Button(action: toggle) {
                Label {
                    Text("This is me").foregroundStyle(Color(.words))
                } icon: {
                    Image(systemName: isMe ? "checkmark.square.fill" : "square")
                }
            }
            // VoiceOver says whether it is on, which a button can't tell it.
            .accessibilityRepresentation { Toggle("This is me", isOn: Binding { isMe } set: { _ in toggle() }) }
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
