import SwiftUI

extension View {
    /// A button with a line around its words, beside or instead of the filled one.
    func outlinedButton() -> some View { buttonStyle(Outlined()) }
}

private struct Outlined: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.detailStrong)
            .multilineTextAlignment(.center)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .frame(minHeight: 44)
            // The largest text wraps the words, and round ends cut into its lines.
            .overlay { RoundedRectangle(cornerRadius: 22).strokeBorder(.primary.opacity(0.6), lineWidth: 1) }
            .contentShape(.rect(cornerRadius: 22))
            .opacity(isEnabled ? configuration.isPressed ? 0.6 : 1 : 0.5)
    }
}
