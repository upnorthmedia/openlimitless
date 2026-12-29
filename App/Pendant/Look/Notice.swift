import SwiftUI

/// What a page says when it has nothing to list: what is so, what that means, and what to do about it. In the band at
/// the top of the page, where its name would be, or under that band with `onThePage()`.
struct Notice<Actions: View>: View {
    let title: String
    let systemImage: String?
    let detail: String?
    let actions: Actions

    @Environment(\.isOnThePage) private var isOnThePage

    init(_ title: String, systemImage: String? = nil, detail: String? = nil, @ViewBuilder actions: () -> Actions) {
        self.title = title
        self.systemImage = systemImage
        self.detail = detail
        self.actions = actions()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    if let systemImage { Image(systemName: systemImage).fontWeight(.semibold).accessibilityHidden(true) }
                    Text(title).accessibilityAddTraits(.isHeader)
                }
                .font(isOnThePage ? .section : .pageName)
                if let detail { Text(detail).font(isOnThePage ? .words : .detail).foregroundStyle(.secondary) }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            if Actions.self != EmptyView.self { Flow(spacing: 12, lineSpacing: 12) { actions } }
        }
    }
}

extension Notice where Actions == EmptyView {
    init(_ title: String, systemImage: String? = nil, detail: String? = nil) {
        self.init(title, systemImage: systemImage, detail: detail) { EmptyView() }
    }
}

extension View {
    /// Under a band that already says which page this is.
    func onThePage() -> some View {
        environment(\.isOnThePage, true).padding(.horizontal, Grid.margin).padding(.vertical, 24)
    }
}

extension EnvironmentValues {
    @Entry fileprivate var isOnThePage = false
}
