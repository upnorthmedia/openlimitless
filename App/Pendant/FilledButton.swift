import SwiftUI

extension View {
    /// Apple's filled button, with a label that can be read on the accent color. That is ink on the page, and amber on a
    /// band and in dark mode.
    func filledButton() -> some View { modifier(FilledButton()) }
}

private struct FilledButton: ViewModifier {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.dynamicTypeSize) private var textSize

    func body(content: Content) -> some View {
        content
            .font(.detailStrong)
            .buttonStyle(.borderedProminent)
            // The usual size is lower than a finger.
            .controlSize(.large)
            // The largest text wraps a label, and the round ends of iOS's own shape cut into its lines.
            .buttonBorderShape(textSize.isAccessibilitySize ? .roundedRectangle(radius: 16) : .automatic)
            // iOS writes the label in white, which can't be read on the dark mode accent. A disabled
            // button has a gray fill instead of the accent, so there OnAccent can't be read either.
            .foregroundStyle(isEnabled ? AnyShapeStyle(Color(.onAccent)) : AnyShapeStyle(.secondary))
    }
}
