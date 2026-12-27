import PendantKit
import ServerKit
import SwiftUI

extension EnvironmentValues {
    /// Nil while pressing words plays them.
    @Entry fileprivate(set) var correcting: Correcting?
}

extension View {
    /// Lets somebody turn pressing words from playing them to correcting them, at the end of a recording's bar.
    /// - Parameter isOffered: false without words, and with a server that can't keep corrections.
    func correctsWords(_ isOn: Binding<Bool>, with correcting: Correcting?, isOffered: Bool) -> some View {
        modifier(WordCorrector(isOn: isOn, correcting: correcting, isOffered: isOffered))
    }

    /// Looks like the field that opens when it's pressed. Nothing moves when its edges appear.
    /// - Parameter open: nil while there is nothing to correct.
    func opensField(_ open: (() -> Void)?) -> some View { modifier(FieldOpener(open: open)) }
}

private struct WordCorrector: ViewModifier {
    @Binding var isOn: Bool
    let correcting: Correcting?
    let isOffered: Bool

    func body(content: Content) -> some View {
        content
            .environment(\.correcting, isOn ? correcting : nil)
            .toolbar {
                if isOn {
                    ToolbarItem(placement: .topBarTrailing) { Button("Done") { isOn = false }.fontWeight(.semibold) }
                } else if isOffered {
                    ToolbarItem(placement: .topBarTrailing) { Button("Correct words", systemImage: "pencil") { isOn = true } }
                }
            }
            .sheet(item: Binding { correcting?.opened } set: { correcting?.opened = $0 }) { opened in
                if let correcting { CorrectionSheet(opened: opened, correcting: correcting) }
            }
            .onChange(of: isOn) { correcting?.stop() }
            .onChange(of: correcting?.offer) { _, offer in
                guard let offer else { return }
                // The sheet closes at the same time, and VoiceOver would leave this out for what it finds under it.
                var said = AttributedString(offer.summary)
                said.accessibilitySpeechAnnouncementPriority = .high
                AccessibilityNotification.Announcement(said).post()
            }
    }
}

private struct FieldOpener: ViewModifier {
    let open: (() -> Void)?

    @Environment(\.dynamicTypeSize) private var textSize

    func body(content: Content) -> some View {
        if let open {
            content
                .frame(maxWidth: .infinity, alignment: .leading)
                .background {
                    RoundedRectangle(cornerRadius: 10)
                        .strokeBorder(Color(.systemGray))
                        .padding(.horizontal, -6)
                        // In the largest text a line's time stands right above the words, not beside them.
                        .padding(.vertical, textSize.isAccessibilitySize ? -1 : -6)
                }
                .contentShape(Rectangle().inset(by: -8))
                .onTapGesture(perform: open)
        } else {
            content
        }
    }
}

extension Correcting.Offer {
    fileprivate var summary: String {
        let lines = same.lines.count == 1 ? "1 more line" : "\(same.lines.count) more lines"
        if isTaken { return "Corrected \(lines)" }
        guard same.words.count == 1 else { return "The same words are in \(lines)" }
        return "“\(same.words[0].heard)” is in \(lines)"
    }

    fileprivate var verb: String {
        if isTaken { return "Undo" }
        return same.lines.count == 1 ? "Correct 1 line" : "Correct \(same.lines.count) lines"
    }
}

/// The title of a recording, which can be corrected like its words.
struct RecordingTitle: View {
    let title: String

    @Environment(\.correcting) private var correcting

    var body: some View {
        if let correcting {
            VStack(alignment: .leading, spacing: 8) {
                SectionTitle(title)
                    .opensField { correcting.opened = .title(title) }
                    .accessibilityAddTraits([.isHeader, .isButton])
                    .accessibilityHint("Corrects the title")
                    .accessibilityAction { correcting.opened = .title(title) }
                if let written = correcting.writtenTitle {
                    Note("Your server wrote “\(written)”", verb: "Undo", spoken: "Undo the title", correcting: correcting) {
                        await correcting.entitle(nil)
                    }
                }
                WhyNot(error: correcting.problem(with: .title))
            }
        } else {
            SectionTitle(title).accessibilityAddTraits(.isHeader)
        }
    }
}

/// Under a line: what the server heard there, and what can be done about other lines with the same wrong words.
struct AboutLine: View {
    let segment: Transcript.Segment
    let correcting: Correcting
    let recording: Recording

    var body: some View {
        let offer = correcting.offer.flatMap { $0.startMs == segment.startMs ? $0 : nil }
        let error = correcting.problem(with: .line(startMs: segment.startMs))
        if segment.heard != nil || offer != nil || error != nil {
            UnderTimedLine(recording: recording) {
                VStack(alignment: .leading, spacing: 4) {
                    if let misheard = segment.misheard {
                        Note("Your server heard “\(misheard)”", verb: "Undo", spoken: "Undo “\(segment.text)”", correcting: correcting) {
                            await correcting.undo(segment)
                        }
                    }
                    WhyNot(error: error)
                    if let offer {
                        Note(offer.summary, verb: offer.verb, spoken: offer.isTaken ? "Undo the other lines" : nil, correcting: correcting) {
                            await correcting.takeOffer()
                        }
                        WhyNot(error: correcting.problem(with: .sameWords))
                    }
                }
            }
        }
    }
}

/// Corrections of an earlier transcript that this one has no place for. Nothing is dropped unsaid.
struct UnplacedCorrections: View {
    let corrections: [Corrections.Unplaced]
    let correcting: Correcting
    let recording: Recording
    let player: RecordingPlayer

    @State private var isOpen = false

    var body: some View {
        if !corrections.isEmpty {
            DisclosureGroup(isExpanded: $isOpen) {
                VStack(alignment: .leading, spacing: 16) {
                    Text("Your server made this transcript again and hears other words here now. Correct those, or remove what you corrected before.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    ForEach(corrections) { correction in
                        let text = "\(correction.kind == .title ? "The title " : "")“\(correction.heard)” was corrected to “\(correction.corrected)”"
                        VStack(alignment: .leading, spacing: 4) {
                            TimedLine(text: text, startMs: correction.startMs, recording: recording, player: player) { play in
                                Text(text)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .contentShape(.rect)
                                    .onTapGesture { play(correction.startMs) }
                            }
                            UnderTimedLine(recording: recording) {
                                VStack(alignment: .leading, spacing: 4) {
                                    Button("Remove") { Task { await correcting.remove(correction) } }
                                        .accessibilityLabel("Remove “\(correction.corrected)”")
                                        .noteButton(correcting)
                                    WhyNot(error: correcting.problem(with: .unplaced(correction.id)))
                                }
                            }
                        }
                    }
                }
                .padding(.top, 8)
            } label: {
                Text(corrections.count == 1 ? "1 correction no longer fits" : "\(corrections.count) corrections no longer fit")
                    .fontWeight(.semibold)
                    .multilineTextAlignment(.leading)
                    .frame(minHeight: 44)
            }
        }
    }
}

/// Something that was said or done about words, and the one button that goes with it.
private struct Note<Changed>: View {
    let text: String
    let verb: String
    /// For VoiceOver, which reads the button without what stands beside it.
    let spoken: String?
    let correcting: Correcting
    let change: () async -> Changed

    @Environment(\.dynamicTypeSize) private var textSize

    init(_ text: String, verb: String, spoken: String?, correcting: Correcting, change: @escaping () async -> Changed) {
        self.text = text
        self.verb = verb
        self.spoken = spoken
        self.correcting = correcting
        self.change = change
    }

    var body: some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            Text(text).font(.subheadline).foregroundStyle(.secondary)
            Button(verb) { Task { _ = await change() } }
                .accessibilityLabel(spoken ?? verb)
                .noteButton(correcting)
        }
    }
}

private extension View {
    func noteButton(_ correcting: Correcting) -> some View {
        font(.subheadline.weight(.semibold))
            .buttonStyle(.borderless)
            .fixedSize()
            .frame(minWidth: 44, minHeight: 44, alignment: .leading)
            .contentShape(.rect)
            .disabled(correcting.changing != nil)
    }
}

/// Why nothing was changed, where the change was asked for.
struct WhyNot: View {
    let error: ServerError?

    var body: some View {
        if let error {
            ProblemLabel(text: error.saysItChanged
                ? "Nothing was saved, because this has changed on your server. Look again."
                : error.localizedDescription)
        }
    }
}
