import PendantKit
import ServerKit
import SwiftUI

extension Transcript.Speaker: @retroactive Identifiable {
    public var id: Int { number }
    /// "Speaker 1" until somebody gives a name.
    var name: String { person?.name ?? "Speaker \(number)" }
}

/// Who says the lines under it, over their words and not over their times. Pressing it asks who that is.
struct SpeakerName: View {
    let turn: Transcript.Turn
    let recording: Recording
    let ask: (Transcript.Speaker) -> Void

    @Environment(\.dynamicTypeSize) private var textSize
    @Environment(\.followsPlayback) private var followsPlayback

    var body: some View {
        HStack(spacing: 12) {
            // At accessibility sizes the words are under the time and not beside it.
            if !textSize.isAccessibilitySize { TimeColumn(recording: recording).accessibilityHidden(true) }
            switch turn {
            case .speaker(let speaker):
                Button {
                    // The page stays while somebody says who this is, and after.
                    followsPlayback.wrappedValue = false
                    ask(speaker)
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 4) {
                        Text(speaker.name).multilineTextAlignment(.leading)
                        Image(systemName: "chevron.right").imageScale(.small).foregroundStyle(.secondary).accessibilityHidden(true)
                    }
                    .font(.headline)
                    // Low in its target, near the words that are this person's.
                    .frame(minWidth: 44, minHeight: 44, alignment: .bottomLeading)
                    .contentShape(.rect)
                }
                .buttonStyle(.borderless)
                .accessibilityHint(speaker.person == nil ? "Asks who this is" : "Changes who this is")
            case .unknown:
                Text("Unknown speaker")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .frame(minHeight: 44, alignment: .bottomLeading)
            }
        }
        // VoiceOver can go from turn to turn.
        .accessibilityAddTraits(.isHeader)
    }
}
