import PendantKit
import ServerKit
import SwiftUI

/// What a recording is about and what to do next, above its words. Nothing when nobody has chosen a
/// model, because then nothing is missing.
struct SummarySection: View {
    let summary: Summary?
    let recording: Recording
    let player: RecordingPlayer

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        if summary?.status == .failed {
            NotWritten(what: "a summary")
        } else if let summary, let title = summary.title {
            VStack(alignment: .leading, spacing: 24) {
                VStack(alignment: .leading, spacing: 8) {
                    SectionTitle(title).accessibilityAddTraits(.isHeader)
                    if let text = summary.summary { Text(text) }
                }
                if !summary.actionItems.isEmpty {
                    // At the largest sizes the time stands over its words, so items need the transcript's
                    // space between them. Smaller, the time's own height sets them apart.
                    VStack(alignment: .leading, spacing: textSize.isAccessibilitySize ? 16 : 4) {
                        Text("Action items").font(.headline).accessibilityAddTraits(.isHeader)
                        ForEach(summary.actionItems, id: \.self) { item in
                            TimedLine(text: item.text, startMs: item.startMs, recording: recording, player: player) { play in
                                Text(item.text)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .contentShape(.rect)
                                    .onTapGesture { play(item.startMs) }
                            }
                            .offersToReminders(item.text, saidAt: item.startMs, in: recording)
                        }
                    }
                }
                SectionTitle("Transcript").accessibilityAddTraits(.isHeader)
            }
        }
    }
}
