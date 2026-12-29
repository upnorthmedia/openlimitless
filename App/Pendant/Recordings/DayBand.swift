import PendantKit
import ServerKit
import SwiftUI

/// What the server wrote about a day, for the band above its recordings.
struct DayNews {
    enum Recap { case written([String]), notReady, failed }

    /// Nil when the server says nothing about the day.
    let recap: Recap?
    let toDos: [ToDo]

    /// - Parameters:
    ///   - recaps: more than one when the server's day ends at another hour than this iPhone's.
    ///   - recordings: those on this iPhone.
    init(_ recaps: [ServerKit.Recap], _ recordings: [RecordingKey: Recording]) {
        toDos = recaps.flatMap { ToDo.all(in: $0, from: recordings) }
        let sentences = recaps.flatMap(\.sentences)
        recap = if recaps.contains(where: { $0.status == .failed }) {
            .failed
        } else if !sentences.isEmpty {
            .written(sentences)
        } else {
            recaps.isEmpty ? nil : .notReady
        }
    }
}

/// A day opens with a band in the icon's ink. Today's says when you recorded and what happened. That of a day that is
/// over is short, so the page is mostly its recordings, and opens its recap and to-dos when asked.
struct DayBand: View {
    let title: String
    let recordings: [Recording]
    let news: DayNews
    let isToday: Bool
    /// Whether the rest of today's recap shows, or an earlier day's recap and to-dos.
    @Binding var isOpen: Bool
    /// Nil on every day but the first.
    let selecting: Selecting?
    /// Brings a recording's row to the finger that pressed it on the day's hours.
    let find: (Recording) -> Void

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text(title)
                    .font(isToday ? .dayName : .earlierDay)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 12)
                if let selecting, !selecting.isOn { SelectButton(selecting: selecting) }
            }
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline) {
                    amount
                    Spacer(minLength: 12)
                    DayBackup(recordings: recordings)
                }
                VStack(alignment: .leading, spacing: 2) {
                    amount
                    DayBackup(recordings: recordings)
                }
            }
            .font(.detail)
            .foregroundStyle(.secondary)
            .padding(.top, isToday ? 0 : 4)
            if isToday, !textSize.isAccessibilitySize { DayStrip(recordings: recordings, find: find).padding(.top, 16) }
            if isToday {
                recap.padding(.top, 16)
            } else if isOpen {
                recap.padding(.top, 14)
            } else {
                opener.padding(.top, 2)
            }
        }
        .band(top: isToday ? 6 : 16, bottom: isToday ? 14 : isOpen ? 12 : hasMore ? 2 : 16)
    }

    private var amount: some View {
        let length = recordings.reduce(0) { $0 + $1.duration }
        return Text("^[\(recordings.count) recording](inflect: true), \(Recording.text(for: length).whole)").monospacedDigit()
    }

    private var hasMore: Bool { news.recap != nil || !news.toDos.isEmpty }

    /// The one line of an earlier day that has more to it.
    @ViewBuilder private var opener: some View {
        if hasMore {
            Button {
                withAnimation(.snappy) { isOpen = true }
            } label: {
                HStack(spacing: 6) {
                    if case .failed = news.recap { Image(systemName: "exclamationmark.triangle").accessibilityHidden(true) }
                    Text(whatItHas)
                    Spacer(minLength: 12)
                    Image(systemName: "chevron.down").font(.caption.weight(.bold)).accessibilityHidden(true)
                }
                .font(.detailStrong)
                .frame(minHeight: 44)
                .contentShape(.rect)
            }
            .buttonStyle(.plain)
        }
    }

    private var whatItHas: String {
        let toDos = news.toDos.isEmpty ? nil : news.toDos.count == 1 ? "1 to-do" : "\(news.toDos.count) to-dos"
        let recap: String? = switch news.recap {
        case .written: "Recap"
        case .notReady: "Recap not ready"
        case .failed: "Could not write the recap"
        case nil: nil
        }
        return [recap, toDos].compactMap(\.self).joined(separator: " and ")
    }

    @ViewBuilder private var recap: some View {
        switch news.recap {
        case .written(let sentences):
            RecapLines(sentences: sentences, isOpen: $isOpen, closesAsAWhole: !isToday)
        case .notReady:
            RecapNote(isOpen: $isOpen, closes: !isToday) { StatusLine("Recap not ready", systemImage: "clock").foregroundStyle(.secondary) }
        case .failed:
            RecapNote(isOpen: $isOpen, closes: !isToday) { NotWritten(what: "this day's recap") }
        case nil:
            if !isToday, isOpen { CloseDay(isOpen: $isOpen) }
        }
    }
}

/// Lets several recordings be picked, at the end of the first day's line.
private struct SelectButton: View {
    let selecting: Selecting

    var body: some View {
        Button { selecting.start() } label: {
            Text("Select")
                .font(.detailStrong)
                .fixedSize()
                // A finger needs 44 pt, which would push the day down.
                .padding(14)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .padding(-14)
        .accessibilityLabel("Select recordings")
    }
}

/// Whether your server has all of a day. Nothing without a server.
private struct DayBackup: View {
    let recordings: [Recording]

    @Environment(AppModel.self) private var model

    var body: some View {
        let states = recordings.compactMap { model.backup?.state(of: $0) }
        let left = states.count { $0 != .backedUp }
        if !states.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: left == 0 ? "checkmark" : states.contains(.backingUp) ? "arrow.up" : "clock").accessibilityHidden(true)
                Text(left == 0 ? "Backed up" : states.contains(.backingUp) ? "Backing up" : "\(left) waiting to back up")
            }
        }
    }
}

/// What happened on a day, one sentence to a line.
private struct RecapLines: View {
    let sentences: [String]
    @Binding var isOpen: Bool
    let closesAsAWhole: Bool

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        Ledger {
            VStack(alignment: .leading, spacing: 9) {
                ForEach(shown.indices, id: \.self) { index in
                    Text(shown[index]).font(.detail).lineSpacing(2).fixedSize(horizontal: false, vertical: true)
                }
                if textSize.isAccessibilitySize { more }
            }
        } lead: {
            VStack(alignment: .leading, spacing: 0) {
                Text("Recap").font(.smallStrong)
                if !textSize.isAccessibilitySize { more }
            }
        }
    }

    /// So many that the recordings stay near the top.
    private var usual: Int { closesAsAWhole ? sentences.count : textSize.isAccessibilitySize ? 1 : 2 }

    private var shown: [String] { isOpen ? sentences : Array(sentences.prefix(usual)) }

    @ViewBuilder private var more: some View {
        if closesAsAWhole {
            CloseDay(isOpen: $isOpen)
        } else if sentences.count > usual {
            let count = sentences.count - usual
            MoreButton(
                count: count, isOpen: isOpen,
                spoken: isOpen ? "Show less of the recap" : "Show \(count) more sentence\(count == 1 ? "" : "s") of the recap"
            ) { isOpen.toggle() }
        }
    }
}

/// Why a day has no recap, where it would be.
private struct RecapNote<Note: View>: View {
    @Binding var isOpen: Bool
    let closes: Bool
    @ViewBuilder let note: Note

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        Ledger {
            VStack(alignment: .leading, spacing: 9) {
                note
                if textSize.isAccessibilitySize, closes { CloseDay(isOpen: $isOpen) }
            }
        } lead: {
            VStack(alignment: .leading, spacing: 0) {
                Text("Recap").font(.smallStrong)
                if !textSize.isAccessibilitySize, closes { CloseDay(isOpen: $isOpen) }
            }
        }
    }
}

private struct CloseDay: View {
    @Binding var isOpen: Bool

    var body: some View { MoreButton(count: 0, isOpen: true, spoken: "Close this day's recap") { isOpen = false } }
}
