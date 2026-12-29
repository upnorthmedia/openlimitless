import SwiftUI

/// What belongs together on a page: its name in the column at the left, and its rows with a hairline between them.
struct PageGroup<Rows: View>: View {
    let name: String
    /// What the rows mean, under them.
    var footer: String?
    @ViewBuilder let rows: Rows

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        Ledger(alignment: .top) {
            VStack(alignment: .leading, spacing: 0) {
                Group(subviews: rows) { rows in
                    ForEach(rows.indices, id: \.self) { index in
                        if index > 0 { Hairline() }
                        rows[index]
                    }
                }
                if let footer {
                    Text(footer)
                        .font(.small)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.bottom, 12)
                }
            }
        } lead: {
            Text(name)
                .font(.smallStrong)
                .foregroundStyle(.secondary)
                // On the line of the first row's words.
                .padding(.top, textSize.isAccessibilitySize ? 6 : 16)
                .accessibilityAddTraits(.isHeader)
        }
        .padding(.horizontal, Grid.margin)
        .padding(.vertical, 8)
        .overlay(alignment: .bottom) { Hairline() }
    }
}

/// A row that opens a page.
struct PageLink<Page: Hashable, Label: View>: View {
    let page: Page
    @ViewBuilder let label: Label

    var body: some View {
        NavigationLink(value: page) { OpensPage { label }.rowHeight() }.buttonStyle(.plain)
    }
}

/// Opens a page from a row of a list that draws its own arrow. Beside a `NavigationLink` iOS 18 draws one too, at the
/// screen's edge, also where `navigationLinkIndicatorVisibility` hides it.
struct RowButton<Label: View>: View {
    let open: () -> Void
    @ViewBuilder let label: Label

    var body: some View {
        // The list's own style, with which all of the row can be pressed, gives the words the tint.
        Button(action: open) { label.foregroundStyle(Color(.words), Color(.details), Color(.hairline)) }
    }
}

/// What a row that opens a page says, and the arrow that tells so. iOS would draw it in the color of the lines.
struct OpensPage<Label: View>: View {
    @ViewBuilder let label: Label

    var body: some View {
        HStack(spacing: 8) {
            label.frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary).accessibilityHidden(true)
        }
    }
}

extension View {
    /// High enough for a finger, and higher for more words.
    func rowHeight() -> some View {
        fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading)
            .contentShape(.rect)
    }
}
