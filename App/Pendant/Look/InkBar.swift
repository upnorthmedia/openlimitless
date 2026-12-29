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
        inkBehindClock()
            // The bar's own color would be the one for a dark page, because its scheme is.
            .toolbarBackground(.hidden, for: .navigationBar)
            .buttonsOnInk()
    }

    /// Whatever scrolls up goes behind this, and never through the clock or a bar's buttons. The clock is white on every
    /// page.
    func inkBehindClock() -> some View {
        overlay(alignment: .top) {
            Color.clear
                .frame(height: 0)
                .frame(maxWidth: .infinity)
                .background(Color(.band), ignoresSafeAreaEdges: .top)
                .accessibilityHidden(true)
        }
    }

    @ViewBuilder private func buttonsOnInk() -> some View {
        if #available(iOS 26, *) {
            // The buttons have pale glass under them, also here. What scrolls under the bar needs no blur, because it
            // is always a band.
            scrollEdgeEffectHidden(true, for: .top)
        } else {
            toolbarColorScheme(.dark, for: .navigationBar)
        }
    }
}
