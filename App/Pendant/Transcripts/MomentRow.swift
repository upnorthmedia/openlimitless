import PendantKit
import ServerKit
import SwiftUI

/// A moment a search or an answer found: in the column when it was said, and beside that in which recording and the
/// words.
struct MomentRow: View {
    let recording: ServerRecording
    /// The same one on this iPhone. Nil when only the server has it.
    let onThisIPhone: Recording?
    /// Nil when nothing says where in it the words are.
    let match: SearchAnswer.Match?
    let words: AttributedString
    /// Under an answer, which should be read first.
    var isSmall = false
    var notes: [String] = []

    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let time = match.map { recording.time(at: $0.startMs, saidAt: $0.saidAt, in: onThisIPhone) }
        let notes = notes + (onThisIPhone == nil ? ["This recording isn't on this iPhone."] : [])
        Ledger {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(title).font(isSmall ? .detailStrong : .rowTitle)
                    Text(words).font(isSmall ? .detail : .snippet).lineSpacing(isSmall ? 2 : 4)
                    ForEach(notes, id: \.self) { Text($0).font(.small).foregroundStyle(.secondary) }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                if onThisIPhone != nil { Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary) }
            }
        } lead: {
            let layout = textSize.isAccessibilitySize
                ? AnyLayout(Flow(spacing: 12, lineSpacing: 2)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 3))
            layout {
                Text(day).font(.detailStrong)
                if let time { Text(time.whole).font(.small).monospacedDigit().foregroundStyle(.secondary) }
            }
        }
        .padding(.vertical, 16)
        .padding(.horizontal, Grid.margin)
        .contentShape(.rect)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            ([title, day, time.map { "At \($0)" }, String(words.characters)] + notes).compactMap(\.self).joined(separator: ", ")
        )
    }

    /// Without one, when the recording began. The column has the day, and the time of what was said.
    private var title: String {
        if let title = summaries.title(of: recording.key, without: model.hidden) ?? recording.title { return title }
        return start.map { "Recorded at \($0.clockTime)" } ?? "Recording \(recording.firstPage)"
    }

    private var start: Date? { onThisIPhone?.startedAt ?? recording.startedAt }

    /// The day of the words, because a recording can go on past midnight.
    private var day: String {
        let said = match.map { recording.date(at: $0.startMs, saidAt: $0.saidAt, in: onThisIPhone) } ?? start
        return said?.shortDayTitle ?? "Date unknown"
    }
}

private extension Date {
    /// "Today", "Yesterday" or "Dec 22", for the narrow column.
    var shortDayTitle: String {
        let calendar = Calendar.current
        if calendar.isDateInToday(self) || calendar.isDateInYesterday(self) { return dayTitle }
        let date = Date.FormatStyle.dateTime.month(.abbreviated).day()
        return formatted(calendar.isDate(self, equalTo: .now, toGranularity: .year) ? date : date.year())
    }
}
