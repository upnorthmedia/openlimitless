import SwiftUI

/// The title in an ink bar. iOS would write it in the color of the page's words.
struct BarTitle: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.detailStrong)
            .foregroundStyle(Color(.words))
            .lineLimit(1)
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
            .environment(\.colorScheme, .dark)
    }
}

extension View {
    /// The bar of a page that was opened from one of the menu's screens, in the ink of the bands.
    func inkBar(_ title: String) -> some View {
        navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .principal) { BarTitle(title).accessibilityAddTraits(.isHeader) } }
            .inkBehindBar()
    }

    /// For a page whose own band goes on under the bar.
    func inkBehindBar() -> some View {
        inkBehindClock().modifier(ButtonsOnInk())
    }

    /// Whatever scrolls up goes behind this, and never through the clock or a bar's buttons. The clock is white on every
    /// page.
    func inkBehindClock() -> some View {
        overlay(alignment: .top) {
            Color.clear
                .frame(height: 0)
                .frame(maxWidth: .infinity)
                .background(Color(.band), ignoresSafeAreaEdges: [.top, .horizontal])
                .accessibilityHidden(true)
        }
    }
}

private struct ButtonsOnInk: ViewModifier {
    @Environment(\.colorScheme) private var pageScheme

    func body(content: Content) -> some View {
        if #available(iOS 26, *) {
            // The buttons have pale glass under them, also here. What scrolls under the bar needs no blur, because it
            // is always a band.
            content.toolbarBackground(.hidden, for: .navigationBar).scrollEdgeEffectHidden(true, for: .top)
        } else {
            // iOS draws the buttons and the search field for a dark bar only while the bar has a background.
            content
                .toolbarBackground(ink, for: .navigationBar)
                .toolbarBackground(.visible, for: .navigationBar)
                .toolbarColorScheme(.dark, for: .navigationBar)
        }
    }

    /// The bar's scheme would turn the color of the bands into the one for a dark page.
    private var ink: Color.Resolved {
        var page = EnvironmentValues()
        page.colorScheme = pageScheme
        return Color(.band).resolve(in: page)
    }
}
