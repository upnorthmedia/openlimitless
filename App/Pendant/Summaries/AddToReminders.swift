import PendantKit
import ServerKit
import SwiftUI

extension View {
    /// Puts a button after an action item that offers it to Reminders, and under it at the largest text sizes.
    func offersToReminders(_ text: String, saidAt milliseconds: Int, in recording: Recording) -> some View {
        modifier(ReminderOffer(button: AddToReminders(text: text, milliseconds: milliseconds, recording: recording)))
    }
}

private struct ReminderOffer: ViewModifier {
    let button: AddToReminders

    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var textSize

    func body(content: Content) -> some View {
        // The link in the reminder would lead nowhere once the samples are deleted.
        if model.isSample { content } else { withButton(content) }
    }

    private func withButton(_ content: Content) -> some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
        return layout {
            content.frame(maxWidth: .infinity, alignment: .leading)
            // What makes it easy to press reaches into the space around the row, so the row stays as tall as it was.
            button.padding(.vertical, textSize.isAccessibilitySize ? 0 : -11)
        }
    }
}

/// Offers an action item to Apple's Reminders through the system's share sheet, where the person can
/// change the words and still leave without adding anything. The app needs no access to anyone's
/// reminders this way. iOS has no permission for only adding one: the app would have to read them all.
private struct AddToReminders: View {
    let text: String
    /// When it was said, from the start of the recording's audio.
    let milliseconds: Int
    let recording: Recording

    /// Whether the person has read where the words can go.
    @AppStorage("KnowsWhereRemindersGo") private var knowsWhereTheyGo = false
    @State private var asks = false
    @State private var isOffered = false

    var body: some View {
        Button {
            if knowsWhereTheyGo { isOffered = true } else { asks = true }
        } label: {
            Label("Add to Reminders", systemImage: "checklist")
                .labelStyle(.iconOnly)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(.rect)
        }
        // In a list, any other style lets the whole row press it.
        .buttonStyle(.borderless)
        .accessibilityLabel("Add “\(text)” to Reminders")
        .alert("Add this to Reminders?", isPresented: $asks) {
            Button("Cancel", role: .cancel) {}
            Button("Continue") {
                knowsWhereTheyGo = true
                isOffered = true
            }
        } message: {
            // Where they go comes first, because the largest text leaves no room for the rest without scrolling.
            Text("If Reminders uses iCloud, the words go to Apple. Choose Reminders next. You can change the words there before you add them.")
        }
        .background {
            if isOffered { ReminderSheet(text: text, moment: moment, said: recording.date(at: milliseconds)) { isOffered = false } }
        }
    }

    private var moment: MomentLink { MomentLink(recording: recording.key, milliseconds: milliseconds) }
}

private struct ReminderSheet: UIViewControllerRepresentable {
    let text: String
    let moment: MomentLink
    /// Nil when the pendant did not know the time.
    let said: Date?
    let whenClosed: () -> Void

    func makeUIViewController(context: Context) -> Presenter {
        Presenter { UIActivityViewController(activityItems: [reminder], applicationActivities: nil) } whenClosed: { whenClosed() }
    }

    func updateUIViewController(_ controller: Presenter, context: Context) {}

    /// One text, because of one Reminders makes one reminder, with a link to press. It ignores a title given
    /// apart from it, and never finishes loading a link that is.
    private var reminder: String {
        let said = said.map { "Said \($0.formatted(date: .abbreviated, time: .shortened))" }
        return [text, said, moment.url.absoluteString].compactMap(\.self).joined(separator: "\n")
    }

    /// Shows the sheet once it is on screen itself, because nothing can be shown over it before.
    final class Presenter: UIViewController {
        private let sheet: () -> UIActivityViewController
        private let whenClosed: () -> Void
        private var hasShown = false

        init(sheet: @escaping () -> UIActivityViewController, whenClosed: @escaping () -> Void) {
            self.sheet = sheet
            self.whenClosed = whenClosed
            super.init(nibName: nil, bundle: nil)
        }

        required init?(coder: NSCoder) { nil }

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            guard !hasShown else { return }
            hasShown = true
            let sheet = sheet()
            // Leaves out what sends to people, so that Reminders isn't lost among them.
            sheet.excludedActivitySectionTypes = .peopleSuggestions
            sheet.excludedActivityTypes = [.airDrop, .message, .mail]
            sheet.completionWithItemsHandler = { [whenClosed] activity, completed, _, _ in
                // Leaving one app's form goes back to the sheet.
                if completed || activity == nil { whenClosed() }
            }
            present(sheet, animated: true)
        }
    }
}
