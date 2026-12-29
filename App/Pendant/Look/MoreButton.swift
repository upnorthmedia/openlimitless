import SwiftUI

/// Opens the rest of what stands beside it, or closes it again. In the time column, under what it belongs to.
struct MoreButton: View {
    /// How many are left out.
    let count: Int
    let isOpen: Bool
    /// What it does, for VoiceOver.
    let spoken: String
    let action: () -> Void

    var body: some View {
        Button {
            withAnimation(.snappy, action)
        } label: {
            HStack(spacing: 4) {
                Text(isOpen ? "Less" : "\(count) more").font(.smallStrong)
                Image(systemName: "chevron.down").font(.caption2.weight(.bold)).rotationEffect(.degrees(isOpen ? 180 : 0))
            }
            .frame(minWidth: 60, minHeight: 44, alignment: .leading)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(spoken)
    }
}
