import PendantKit
import SwiftUI

/// What a recording is about, when it was and who spoke, in the band at the top of its page.
struct RecordingHeader: View {
    let recording: Recording
    /// Nil while nobody has written one. Then the time leads, as in the list.
    var title: String?
    var people: [String] = []
    /// Whether the two parts are named right under it, in the same ink.
    var hasTabs = false

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Group {
                if let title { RecordingTitle(title: title) } else { PageName(recording.title) }
            }
            // It is large already.
            .dynamicTypeSize(...DynamicTypeSize.accessibility1)
            Flow(spacing: 16, lineSpacing: 2) {
                Text(title == nil ? day : "\(day), \(recording.title.whole)")
                if recording.duration > 0 { Text(recording.durationText.whole) }
            }
            .monospacedDigit()
            .padding(.top, 6)
            .accessibilityElement(children: .combine)
            // At the largest sizes every turn names its speaker right above the words, and this would only push them down.
            if !people.isEmpty, !textSize.isAccessibilitySize {
                Text("With \(people.formatted())").fixedSize(horizontal: false, vertical: true).padding(.top, 3)
            }
            if recording.hasEncryptedAudio, recording.duration > 0 {
                Label("Part of this recording is encrypted and left out.", systemImage: "lock")
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 6)
            }
        }
        .font(.detail)
        .foregroundStyle(.secondary)
        .band(top: 4, bottom: hasTabs ? 6 : 18)
    }

    private var day: String { recording.startedAt?.dayTitle ?? "Date unknown" }
}

/// The largest words of a page, in its band.
struct PageName: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.pageName)
            .foregroundStyle(Color(.words))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
    }
}

/// The two parts of a recording's page.
enum RecordingPart: String, CaseIterable {
    case summary = "Summary", transcript = "Transcript"
}

/// They stay under the bar while the page scrolls.
struct RecordingTabs: View {
    @Binding var part: RecordingPart

    var body: some View {
        HStack(spacing: 26) {
            ForEach(RecordingPart.allCases, id: \.self) { one in
                let isOpen = part == one
                Button { part = one } label: {
                    Text(one.rawValue)
                        .font(isOpen ? .rowTitle : .words)
                        .foregroundStyle(isOpen ? .primary : .secondary)
                        .padding(.vertical, 12)
                        .frame(minHeight: 44)
                        .overlay(alignment: .bottom) { if isOpen { Color(.amber).frame(height: 3) } }
                        .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isOpen ? .isSelected : [])
            }
        }
        // Both have to fit beside each other.
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
        .band(top: 0, bottom: 0)
    }
}

/// Names what stands under the band of a recording's page, for a scroll to where it begins.
struct RecordingPageContent: Hashable {}

/// A recording's page. Its band scrolls away, and the title then goes on in the bar.
struct RecordingPage<Band: View, Content: View>: View {
    let title: String
    @Binding var hasBandGone: Bool
    /// What stays under the bar is the header of a section.
    @ViewBuilder let content: Content
    @ViewBuilder let band: Band

    @State private var bandHeight = CGFloat.infinity

    var body: some View {
        ScrollView {
            VStack(spacing: 0) {
                band.onGeometryChange(for: CGFloat.self) { $0.size.height } action: { bandHeight = $0 }
                // Without the band, whose height a lazy stack only guesses once it is off the screen. A scroll to
                // where the content begins would then miss by as much as a screen at the largest text sizes.
                LazyVStack(alignment: .leading, spacing: 0, pinnedViews: .sectionHeaders) { content }
                    .id(RecordingPageContent())
            }
        }
        .onScrollGeometryChange(for: Bool.self) { [bandHeight] page in
            // A part that starts right under the band stands on a fraction of a point.
            page.contentOffset.y + page.contentInsets.top > bandHeight - 1
        } action: { hasBandGone = $1 }
        .beginsWithABand()
        .inkBehindBar()
        .toolbar {
            ToolbarItem(placement: .principal) {
                BarTitle(title)
                    .opacity(hasBandGone ? 1 : 0)
                    // The band says it, wherever the page is.
                    .accessibilityHidden(true)
            }
        }
    }
}
