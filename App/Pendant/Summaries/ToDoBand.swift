import PendantKit
import ServerKit
import SwiftUI

/// Something left to do, and where in which recording it was said.
struct ToDo: Hashable {
    let text: String
    let milliseconds: Int
    /// "4:10 PM", or how far into the recording it was when the pendant did not know the time.
    let time: String
    /// Nil when it isn't on this iPhone.
    let recording: Recording?

    init(_ item: Summary.ActionItem, in recording: Recording) {
        text = item.text
        milliseconds = item.startMs
        time = recording.time(at: item.startMs)
        self.recording = recording
    }

    /// - Parameter recordings: those on this iPhone.
    static func all(in recap: Recap, from recordings: [RecordingKey: Recording]) -> [ToDo] {
        recap.newestFirst.map { source, item in
            let recording = recordings[source.key]
            let time = source.time(at: item.startMs, saidAt: item.saidAt, in: recording)
            return ToDo(text: item.text, milliseconds: item.startMs, time: time, recording: recording)
        }
    }

    private init(text: String, milliseconds: Int, time: String, recording: Recording?) {
        self.text = text
        self.milliseconds = milliseconds
        self.time = time
        self.recording = recording
    }
}

/// What is left to do, in the one amber band of a page.
struct ToDoBand: View {
    let toDos: [ToDo]
    /// Nil shows all of them, as a recording's own page does. Otherwise the first stands in the open and the rest are
    /// folded, because a full day can have dozens and the recordings come after them.
    var isOpen: Binding<Bool>?
    let play: (ToDo) -> Void

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        Ledger {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(shown.indices, id: \.self) { index in
                    ToDoLine(toDo: shown[index], play: play)
                        .padding(.top, index == 0 ? 0 : 10)
                        .padding(.bottom, 8)
                        .overlay(alignment: .top) { if index > 0 { Hairline() } }
                }
                if textSize.isAccessibilitySize { more }
            }
        } lead: {
            VStack(alignment: .leading, spacing: 0) {
                Text("To do").font(.smallStrong).accessibilityAddTraits(.isHeader)
                if !textSize.isAccessibilitySize { more }
            }
        }
        .amberBand()
    }

    private var shown: [ToDo] { isOpen?.wrappedValue == false ? Array(toDos.prefix(1)) : toDos }

    @ViewBuilder private var more: some View {
        if let isOpen, toDos.count > 1 {
            let count = toDos.count - 1
            MoreButton(
                count: count, isOpen: isOpen.wrappedValue,
                spoken: isOpen.wrappedValue ? "Show fewer to-dos" : "Show \(count) more to-do\(count == 1 ? "" : "s")"
            ) { isOpen.wrappedValue.toggle() }
        }
    }
}

/// The words, which play it, then when it was said and the way to keep it.
private struct ToDoLine: View {
    let toDo: ToDo
    let play: (ToDo) -> Void

    @Environment(AppModel.self) private var model
    @State private var isAskedToRemind = false

    var body: some View {
        if let recording = toDo.recording {
            let line = lines
                // One thing to VoiceOver, with what can be done with it as its actions.
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(toDo.text)
                .accessibilityValue(said)
                .accessibilityAddTraits(.isButton)
                .accessibilityHint("Plays it")
                .accessibilityAction { play(toDo) }
            if canRemind {
                line
                    .accessibilityAction(named: "Add to Reminders") { isAskedToRemind = true }
                    .offersToReminders($isAskedToRemind, toDo.text, saidAt: toDo.milliseconds, in: recording)
            } else {
                line
            }
        } else {
            lines.accessibilityElement(children: .combine)
        }
    }

    /// The link in the reminder would lead nowhere without the recording, or once the samples are deleted.
    private var canRemind: Bool { toDo.recording != nil && !model.isSample }

    private var said: String { "Said \(toDo.time)" }

    private var lines: some View {
        VStack(alignment: .leading, spacing: 3) {
            Button { play(toDo) } label: {
                Text(toDo.text)
                    .font(.toDo)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    // A finger that lands on the time under them means the words too.
                    .padding(.bottom, 24)
                    .contentShape(.rect)
                    .padding(.bottom, -24)
            }
            .buttonStyle(.plain)
            .allowsHitTesting(toDo.recording != nil)
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    time
                    Spacer(minLength: 0)
                    remind
                }
                VStack(alignment: .leading, spacing: 4) {
                    time
                    remind
                }
            }
        }
    }

    private var time: some View {
        Text("Said \(toDo.time.whole)").font(.small).monospacedDigit().foregroundStyle(.secondary).allowsHitTesting(false)
    }

    @ViewBuilder private var remind: some View {
        if canRemind {
            Button { isAskedToRemind = true } label: {
                HStack(spacing: 4) {
                    Image(systemName: "plus").font(.caption2.weight(.bold))
                    Text("Add to Reminders").font(.smallStrong)
                }
                // 44 pt for a finger, without room between the lines.
                .padding(.vertical, 14)
                .contentShape(.rect)
                .padding(.vertical, -14)
            }
            .buttonStyle(.plain)
        }
    }
}
