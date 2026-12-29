import SwiftUI

/// What a section of such a page means, under its rows.
struct PageNote: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View { Text(text).font(.detail).foregroundStyle(.secondary).textCase(nil) }
}

extension Text {
    /// What belongs in an empty field. The page's third color, which a field would take by itself, is for lines.
    static func prompt(_ words: String) -> Text { Text(words).foregroundStyle(Color(.details)) }
}

/// The rows of a page that was opened from one of the four screens, or of a sheet: on the page's own color, from edge
/// to edge, with a hairline between them.
struct PageList<Rows: View>: View {
    @ViewBuilder let rows: Rows

    var body: some View {
        List {
            Group { rows }
                .listRowInsets(EdgeInsets(top: 12, leading: Grid.margin, bottom: 12, trailing: Grid.margin))
                .listRowBackground(Color(.page))
                .listRowSeparatorTint(Color(.hairline))
                .listSectionSeparator(.hidden)
                // Otherwise the line under a row with an icon starts at its words.
                .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
        }
        .listStyle(.grouped)
        .listSectionSpacing(16)
        // A grouped list begins 35 pt down, which on a page of one color reads as something missing.
        .contentMargins(.top, 8, for: .scrollContent)
        .scrollContentBackground(.hidden)
        .page()
    }
}
