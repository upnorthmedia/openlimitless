import SwiftUI

/// Text with a company's host name in it, which goes to a new line only before a dot.
///
/// iOS would write "api.openai.-com" at the largest text size, and that is another name.
struct HostName: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        // A zero-width space, which allows a line to end and draws nothing.
        Text(text.replacing(".", with: "\u{200B}.")).accessibilityLabel(text)
    }
}
