import SwiftUI

enum Grid {
    /// Between the words and the screen's edges. Bands go past it, to the edges.
    static let margin: CGFloat = 20
    static let gap: CGFloat = 14
}

/// One line of a page: at the left when it was, who said it or what it is, and the words beside it. That
/// column is as wide on every screen, so the words start at the same edge everywhere.
struct Ledger<Lead: View, Content: View>: View {
    var alignment = VerticalAlignment.firstTextBaseline
    @ViewBuilder let content: Content
    @ViewBuilder let lead: Lead

    @Environment(\.dynamicTypeSize) private var textSize
    @ScaledMetric(relativeTo: .subheadline) private var column: CGFloat = 76

    var body: some View {
        // The largest words need the whole width.
        if textSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 6) {
                lead
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            HStack(alignment: alignment, spacing: Grid.gap) {
                lead.frame(width: column, alignment: .leading)
                content.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

/// Between rows, from the margin to the edge of the screen.
struct Hairline: View {
    var body: some View { Rectangle().fill(.tertiary).frame(height: 1).accessibilityHidden(true) }
}

/// Whole things side by side. One that doesn't fit goes to the next line instead of breaking.
struct Flow: Layout {
    var spacing: CGFloat = 14
    var lineSpacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let places = places(of: subviews, within: proposal.width ?? .infinity)
        return CGSize(width: places.map(\.maxX).max() ?? 0, height: places.map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, place) in zip(subviews, places(of: subviews, within: bounds.width)) {
            view.place(at: CGPoint(x: bounds.minX + place.minX, y: bounds.minY + place.minY), proposal: ProposedViewSize(place.size))
        }
    }

    private func places(of subviews: Subviews, within width: CGFloat) -> [CGRect] {
        var places: [CGRect] = []
        var next = CGPoint.zero
        var line: CGFloat = 0
        for view in subviews {
            var size = view.sizeThatFits(.unspecified)
            // One that is wider than the page by itself has to break after all.
            if size.width > width { size = view.sizeThatFits(ProposedViewSize(width: width, height: nil)) }
            if next.x > 0, next.x + size.width > width {
                next = CGPoint(x: 0, y: next.y + line + lineSpacing)
                line = 0
            }
            places.append(CGRect(origin: next, size: size))
            next.x += size.width + spacing
            line = max(line, size.height)
        }
        return places
    }
}

extension String {
    /// A time or a length stays on one line: "1 hr 56 min" never breaks inside.
    var whole: String { replacingOccurrences(of: " ", with: "\u{00A0}") }
}
