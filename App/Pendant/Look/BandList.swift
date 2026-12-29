import SwiftUI

extension View {
    /// A list whose rows are bands and lines from edge to edge, on the page's own color.
    func listOfBands() -> some View { modifier(BandList()) }

    /// For the rows of such a list. They bring their own margins and lines.
    func edgeToEdge() -> some View {
        listRowInsets(EdgeInsets()).listRowSeparator(.hidden).listRowBackground(Color(.page))
    }

    /// Joins two bands of the same ink.
    func onTheBand() -> some View { band(top: 0, bottom: 0) }
}

private struct BandList: ViewModifier {
    func body(content: Content) -> some View {
        content
            .listStyle(.plain)
            .listRowSpacing(0)
            // A hairline is a row too.
            .environment(\.defaultMinListRowHeight, 1)
            .scrollContentBackground(.hidden)
            .contentMargins(.vertical, 0, for: .scrollContent)
            .contentMargins(.bottom, 40, for: .scrollContent)
            .beginsWithABand()
    }
}
