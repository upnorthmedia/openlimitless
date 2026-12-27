import LinkPresentation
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

    @Environment(\.dynamicTypeSize) private var textSize

    func body(content: Content) -> some View {
        let layout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
        layout {
            content.frame(maxWidth: .infinity, alignment: .leading)
            button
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
            Text("Choose Reminders next. You can change the words there before you add them. If your Reminders sync with iCloud, the words go to Apple.")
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
        Presenter { UIActivityViewController(activityItems: activityItems, applicationActivities: nil) } whenClosed: { whenClosed() }
    }

    func updateUIViewController(_ controller: Presenter, context: Context) {}

    private var activityItems: [Any] {
        let said = said.map { "Said \($0.formatted(date: .abbreviated, time: .shortened))" }
        return [ReminderText(words: text, note: [said, moment.url.absoluteString].compactMap(\.self))]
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

/// Reminders makes one reminder of one text, takes no title or note apart from it, and makes the link in it
/// one to press.
private final class ReminderText: NSObject, UIActivityItemSource {
    private let words: String
    private let whole: String

    init(words: String, note: [String]) {
        self.words = words
        whole = ([words] + note).joined(separator: "\n")
    }

    func activityViewControllerPlaceholderItem(_ controller: UIActivityViewController) -> Any { whole }

    func activityViewController(_ controller: UIActivityViewController, itemForActivityType type: UIActivity.ActivityType?) -> Any? { whole }

    /// What the top of the sheet shows, which is empty otherwise.
    func activityViewControllerLinkMetadata(_ controller: UIActivityViewController) -> LPLinkMetadata? {
        let metadata = LPLinkMetadata()
        metadata.title = words
        return metadata
    }
}
