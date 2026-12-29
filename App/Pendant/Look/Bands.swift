import SwiftUI

extension View {
    /// The band in the icon's own ink that opens a day or a page.
    func band(top: CGFloat = 18, bottom: CGFloat = 20) -> some View {
        modifier(Band(color: Color(.band), words: Color(.words), details: Color(.bandDetails), scheme: .dark, top: top, bottom: bottom))
    }

    /// The one amber band of a page, for what is left to do.
    func amberBand(top: CGFloat = 14, bottom: CGFloat = 4) -> some View {
        modifier(Band(color: Color(.amber), words: Color(.onAmber), details: Color(.amberDetails), scheme: .light, top: top, bottom: bottom))
    }

    /// The page behind everything, with its words. On it and on a band, `.primary` is for words, `.secondary` for
    /// details and `.tertiary` for lines. A `Text` takes iOS's own gray for `.secondary` instead, unless an `AppType` or
    /// another view's modifier comes before it.
    func page() -> some View {
        font(.words)
            .foregroundStyle(Color(.words), Color(.details), Color(.hairline))
            .background(Color(.page), ignoresSafeAreaEdges: .all)
    }

    /// For a page that scrolls and has a band at its top.
    func beginsWithABand() -> some View { modifier(BandAtTheTop()) }
}

/// The band goes on above itself, or the page would show between it and the clock when it is pulled down.
private struct BandAtTheTop: ViewModifier {
    @State private var pulled: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .onScrollGeometryChange(for: CGFloat.self) { max(0, -$0.contentOffset.y - $0.contentInsets.top) } action: { pulled = $1 }
            .background(alignment: .top) { Color(.band).frame(height: pulled).ignoresSafeArea(edges: .horizontal) }
            .page()
    }
}

/// From edge to edge, without corners or a shadow.
private struct Band: ViewModifier {
    let color: Color
    let words: Color
    let details: Color
    /// The band is dark on a light page too, and the amber one light on a dark page. Whatever stands on it takes the
    /// colors that can be read there: buttons, warnings, and the system's own progress.
    let scheme: ColorScheme
    let top: CGFloat
    let bottom: CGFloat

    @Environment(\.colorScheme) private var pageScheme
    @Environment(\.besideRows) private var besideRows
    @Environment(\.isBandRow) private var isBandRow

    func body(content: Content) -> some View {
        content
            .padding(.horizontal, Grid.margin)
            .padding(.top, top)
            .padding(.bottom, bottom)
            // At the largest text a list makes a row a point or two taller than what is in it, and the page would show
            // there as a line.
            .frame(maxWidth: .infinity, maxHeight: isBandRow ? .infinity : nil, alignment: .leading)
            .foregroundStyle(words, details, Color(.hairline))
            .environment(\.colorScheme, scheme)
            .environment(\.pageScheme, pageScheme)
            // Beside the camera too, when the phone is turned.
            .background {
                color.ignoresSafeArea(edges: .horizontal).padding(.leading, -besideRows.leading).padding(.trailing, -besideRows.trailing)
            }
    }
}

extension EnvironmentValues {
    /// Whether the page around a band is light or dark.
    @Entry fileprivate var pageScheme = ColorScheme.light
}

/// What a band draws a measure on: the storage, or the hours of a day.
struct BandTrack: View {
    @Environment(\.pageScheme) private var pageScheme

    var body: some View { Rectangle().fill(Color(.bandTrack)).environment(\.colorScheme, pageScheme) }
}
