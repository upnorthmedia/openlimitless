import SwiftUI

extension View {
    /// One of the menu's screens: no navigation bar, because the menu already says where you are.
    func mainScreen(_ title: String) -> some View { modifier(MainScreen(title: title)) }

    /// iOS 18 puts the search field in the navigation bar, so there Search has to keep its bar.
    @ViewBuilder func searchScreen(_ title: String) -> some View {
        if #available(iOS 26, *) {
            mainScreen(title)
        } else {
            navigationTitle(title).navigationBarTitleDisplayMode(.inline).modifier(PageMeasure())
        }
    }
}

private struct MainScreen: ViewModifier {
    let title: String

    func body(content: Content) -> some View {
        content
            .modifier(PageMeasure())
            // Names the way back from a page opened here.
            .navigationTitle(title)
            .toolbar(.hidden, for: .navigationBar)
            .overlay(alignment: .top) {
                // Without a bar, rows scroll up behind the clock. iOS 26's soft edge alone leaves both unreadable.
                Color.clear
                    .frame(height: 0)
                    .frame(maxWidth: .infinity)
                    .background(Color(.systemGroupedBackground), ignoresSafeAreaEdges: .top)
                    .accessibilityHidden(true)
            }
            .overlay(alignment: .top) {
                // VoiceOver doesn't read the title of a hidden bar.
                Color.clear
                    .frame(height: 1)
                    .allowsHitTesting(false)
                    .accessibilityElement()
                    .accessibilityLabel(title)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilitySortPriority(1)
            }
    }
}

/// What a list says in the middle of the page when it has no rows. As a row it can still be
/// scrolled when the largest text needs more than the page.
struct MiddleOfPage<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.pageHeight) private var pageHeight

    var body: some View {
        content
            // The rest is the list's own margins. More, and iOS 18 puts the menu on a bar as if there were more to scroll to.
            .frame(maxWidth: .infinity, minHeight: pageHeight * 0.9)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
    }
}

extension EnvironmentValues {
    /// Between the clock and the menu.
    @Entry fileprivate var pageHeight: CGFloat = 0
}

extension View {
    /// Tells `MiddleOfPage` how high the page is. The menu's screens already do.
    func measuresPage() -> some View { modifier(PageMeasure()) }
}

private struct PageMeasure: ViewModifier {
    @State private var height: CGFloat = 0

    func body(content: Content) -> some View {
        content.environment(\.pageHeight, height).onGeometryChange(for: CGFloat.self, of: \.size.height) { height = $0 }
    }
}

/// The name of a day or a section, which leads a screen that has no title.
struct SectionTitle: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        // A list makes its headers gray, and on iOS 18 capitals too.
        Text(text).font(.title3.weight(.semibold)).foregroundStyle(Color(.label)).textCase(nil)
    }
}

/// An icon, and beside it everything else, so all of it starts at the same edge.
struct IconColumn<Icon: View, Content: View>: View {
    @ViewBuilder let content: Content
    @ViewBuilder let icon: Icon

    @Environment(\.dynamicTypeSize) private var textSize
    @ScaledMetric(relativeTo: .headline) private var iconWidth = 22

    var body: some View {
        // The largest words need the whole width.
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 8))
        layout {
            icon.font(.headline).frame(width: iconWidth).accessibilityHidden(true)
            content
        }
    }
}
