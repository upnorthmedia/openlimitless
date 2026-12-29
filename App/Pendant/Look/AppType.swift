import SwiftUI

/// The app's own words, in Radio Canada. Bars, the menu and alerts keep the system's font.
///
/// Each has a size of its own at the usual text size and grows with one of Apple's text styles from there.
struct AppType {
    fileprivate enum Face: String {
        case regular = "RadioCanada-Regular", semibold = "RadioCanada-SemiBold", bold = "RadioCanada-Bold"

        /// iOS makes only its own font heavier when somebody turns on Bold Text.
        var heavier: Self { self == .regular ? .semibold : .bold }
    }

    private let size: CGFloat
    private let face: Face
    private let style: Font.TextStyle

    fileprivate init(_ size: CGFloat, _ face: Face, like style: Font.TextStyle) {
        self.size = size
        self.face = face
        self.style = style
    }

    func font(_ weight: LegibilityWeight?) -> Font {
        .custom((weight == .bold ? face.heavier : face).rawValue, size: size, relativeTo: style)
    }

    /// "Today", which leads the whole app.
    static let dayName = AppType(36, .bold, like: .largeTitle)
    /// What a page is about, in the band at its top.
    static let pageName = AppType(27, .bold, like: .title)
    static let earlierDay = AppType(26, .bold, like: .title)
    static let section = AppType(20, .semibold, like: .title3)
    static let rowTitle = AppType(17, .semibold, like: .headline)
    static let words = AppType(17, .regular, like: .body)
    /// What somebody said, a little larger than the app's words about it.
    static let said = AppType(17.5, .regular, like: .body)
    static let saidStrong = AppType(17.5, .semibold, like: .body)
    static let toDo = AppType(16, .semibold, like: .callout)
    static let snippet = AppType(16, .regular, like: .callout)
    static let snippetStrong = AppType(16, .semibold, like: .callout)
    static let detail = AppType(15, .regular, like: .subheadline)
    static let detailStrong = AppType(15, .semibold, like: .subheadline)
    static let small = AppType(13, .regular, like: .footnote)
    static let smallStrong = AppType(13, .semibold, like: .footnote)
    static let hour = AppType(12, .regular, like: .caption2)
}

extension View {
    func font(_ type: AppType) -> some View { modifier(Typeset(type: type)) }
}

private struct Typeset: ViewModifier {
    let type: AppType

    @Environment(\.legibilityWeight) private var weight

    func body(content: Content) -> some View { content.font(type.font(weight)) }
}

extension String {
    /// iOS puts a narrow space before "PM". Radio Canada has none, and the one of another font is too narrow in it.
    var inOneFont: String { replacingOccurrences(of: "\u{202F}", with: "\u{00A0}") }
}

extension Date {
    /// "4:10 PM", or "16:10" where people count to 24.
    var clockTime: String { formatted(date: .omitted, time: .shortened).inOneFont }
}
