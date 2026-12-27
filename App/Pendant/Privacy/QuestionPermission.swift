import SwiftUI

/// Asks, before the first question to a company, whether it may have it.
struct QuestionPermission: View {
    let host: String
    let send: () -> Void

    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        IconColumn {
            VStack(alignment: .leading, spacing: 12) {
                HostName("Send your questions to\n\(host)?").font(.headline)
                VStack(alignment: .leading, spacing: 8) {
                    Text("The company behind this address would get this question, the lines that may answer it and the names you gave their speakers. Audio is never sent.")
                    Text("It already gets the words of every transcript, because your server's own settings send them.")
                    Text("Your yes covers later questions too, until you turn it off in Settings.")
                }
                .font(.subheadline)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 12) { buttons }
                    VStack(alignment: .leading, spacing: 12) { buttons }
                }
                .controlSize(.large)
            }
        } icon: {
            Image(systemName: "questionmark.bubble")
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder private var buttons: some View {
        Button("Send question", action: send).filledButton()
        Button("Don't send") { dismiss() }
            .buttonStyle(.bordered)
            // The shape that `filledButton` has beside it.
            .buttonBorderShape(textSize.isAccessibilitySize ? .roundedRectangle(radius: 16) : .automatic)
    }
}
