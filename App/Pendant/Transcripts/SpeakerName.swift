import PendantKit
import ServerKit
import SwiftUI

extension Transcript.Speaker: @retroactive Identifiable {
    public var id: Int { number }
}

extension Transcript.Turn {
    var name: String {
        switch self {
        case .speaker(let speaker): speaker.name
        case .unknown: "Unknown speaker"
        }
    }
}

/// Who speaks and when, in the column beside the words, so the eye finds a voice without reading them. Pressing a name
/// asks who that is, and pressing the time plays from it.
struct LineLead: View {
    /// Nil when the line goes on with what the one before it says.
    let turn: Transcript.Turn?
    let start: String
    let ask: (Transcript.Speaker) -> Void
    let play: () -> Void

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(Flow(spacing: 12, lineSpacing: 2)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
        layout {
            switch turn {
            case .speaker(let speaker):
                Button { ask(speaker) } label: { name(speaker.name).font(.detailStrong).reaches(up: 25, down: 2) }.buttonStyle(.plain)
            case .unknown: name("Unknown speaker").font(.detail).foregroundStyle(.secondary)
            case nil: EmptyView()
            }
            Button(action: play) {
                Text(start.whole).font(.small).monospacedDigit().foregroundStyle(.secondary).reaches(up: turn == nil ? 4 : 0, down: 28)
            }
            .buttonStyle(.plain)
        }
    }

    /// Breaks only between its words. A longer one is drawn smaller.
    private func name(_ text: String) -> some View {
        Flow(spacing: 4, lineSpacing: 0) {
            let parts = text.split(separator: " ")
            ForEach(parts.indices, id: \.self) { Text(parts[$0]).lineLimit(1).minimumScaleFactor(0.6) }
        }
    }
}

private extension View {
    /// A finger needs 44 pt, and nothing may move for that. Where a turn is too low for both, the name of the next one
    /// takes what the time would reach into.
    func reaches(up: CGFloat, down: CGFloat) -> some View {
        frame(minWidth: 60, alignment: .leading)
            .padding(.top, up)
            .padding(.bottom, down)
            .contentShape(.rect)
            .padding(.top, -up)
            .padding(.bottom, -down)
    }
}
