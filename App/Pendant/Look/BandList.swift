import SwiftUI

extension View {
    /// A list whose rows are bands and lines from edge to edge, on the page's own color.
    func listOfBands() -> some View { modifier(BandList()) }

    /// For the rows of such a list. They bring their own margins and lines.
    func edgeToEdge() -> some View { modifier(BandListRow()) }

    /// Joins two bands of the same ink.
    func onTheBand() -> some View { band(top: 0, bottom: 0) }
}

extension EnvironmentValues {
    /// How far a row of a list of bands keeps from the screen's edges when the phone is turned, for the camera.
    @Entry fileprivate(set) var besideRows = EdgeInsets()
    /// Whether this is a row of such a list.
    @Entry fileprivate(set) var isBandRow = false
}

private struct BandListRow: ViewModifier {
    @Environment(\.besideRows) private var besideRows

    func body(content: Content) -> some View {
        content
            .padding(besideRows)
            .environment(\.isBandRow, true)
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Color(.page))
    }
}

private struct BandList: ViewModifier {
    @State private var besideRows = EdgeInsets()

    func body(content: Content) -> some View {
        content
            .environment(\.besideRows, besideRows)
            .listStyle(.plain)
            .listRowSpacing(0)
            // A hairline is a row too.
            .environment(\.defaultMinListRowHeight, 1)
            .scrollContentBackground(.hidden)
            .contentMargins(.vertical, 0, for: .scrollContent)
            .contentMargins(.bottom, 40, for: .scrollContent)
            // A list keeps its rows, and whatever is behind them, away from the camera. The rows do that instead, so
            // that a band can go on to the edge.
            .ignoresSafeArea(.container, edges: .horizontal)
            .onGeometryChange(for: EdgeInsets.self) { page in
                EdgeInsets(top: 0, leading: page.safeAreaInsets.leading, bottom: 0, trailing: page.safeAreaInsets.trailing)
            } action: {
                besideRows = $0
            }
            .beginsWithABand()
    }
}
