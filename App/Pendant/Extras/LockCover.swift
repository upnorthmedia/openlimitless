import ExtrasKit
import SwiftUI
import UIKit

/// Lays the locked screen over everything the app shows, sheets and dialogs included.
///
/// It is a window of its own, because a view in the app's window lies under every sheet. The app's own
/// windows are hidden meanwhile, so VoiceOver can't read what is under it either.
@MainActor final class LockCover {
    private let lock: AppLock
    private var window: UIWindow?
    private var hidden: [UIWindow] = []

    init(lock: AppLock) {
        self.lock = lock
        // SwiftUI's scene phase changes a moment later, and iOS may have taken its picture by then.
        on(UIApplication.willResignActiveNotification) { $0.lock.leftTheFront() }
        on(UIApplication.didEnterBackgroundNotification) { $0.lock.wentToTheBackground() }
        on(UIApplication.didBecomeActiveNotification) { $0.lock.cameToTheFront() }
        on(UIScene.willConnectNotification) { _ in }
        follow()
    }

    private func on(_ name: Notification.Name, _ change: @escaping @MainActor (LockCover) -> Void) {
        NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                change(self)
                self.update()
            }
        }
    }

    /// An unlock comes from the owner's answer, not from one of the notifications.
    private func follow() {
        withObservationTracking { _ = lock.isCovering } onChange: { [weak self] in
            Task { @MainActor in
                self?.update()
                self?.follow()
            }
        }
    }

    private func update() {
        lock.isCovering ? cover() : uncover()
    }

    private func cover() {
        guard let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first else { return }
        if window?.windowScene !== scene {
            let window = UIWindow(windowScene: scene)
            // Alerts and menus are windows too.
            window.windowLevel = .alert + 1
            window.rootViewController = UIHostingController(rootView: LockedScreen(lock: lock).tint(Color(.accent)))
            self.window = window
        }
        window?.isHidden = false
        for shown in scene.windows where shown !== window && !shown.isHidden && shown.windowLevel < .alert + 1 {
            // The keyboard is in a window of the system's, above this one.
            shown.endEditing(true)
            shown.isHidden = true
            hidden.append(shown)
        }
    }

    private func uncover() {
        guard let window, !window.isHidden else { return }
        for window in hidden { window.isHidden = false }
        hidden.first?.makeKey()
        hidden = []
        window.isHidden = true
    }
}

extension AppLock {
    /// VoiceOver says an announcement whatever is on the screen, so there is none while the cover is up.
    func announce(_ words: String) { announce(AttributedString(words)) }

    func announce(_ words: AttributedString) {
        if !isCovering { AccessibilityNotification.Announcement(words).post() }
    }
}

/// All there is to see of a locked app.
private struct LockedScreen: View {
    let lock: AppLock

    var body: some View {
        // A scroll view has a scroll bar for VoiceOver even when all of it shows.
        ViewThatFits(in: .vertical) {
            words
            ScrollView { words }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(.band), ignoresSafeAreaEdges: .all)
    }

    private var words: some View {
        VStack(spacing: 20) {
            PendantMark().frame(width: 72)
            VStack(spacing: 8) {
                Text("Wordfob is locked").font(.pageName).accessibilityAddTraits(.isHeader)
                if let problem { Text(problem).font(.detail).foregroundStyle(.secondary) }
            }
            .fixedSize(horizontal: false, vertical: true)
            if lock.isLocked {
                Button("Unlock Wordfob") { Task { await lock.unlock() } }.filledButton().disabled(lock.isAsking)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .band()
    }

    private var problem: String? {
        switch lock.problem {
        case .notRecognized: "That didn't work. Try again."
        case .noPasscode: "This iPhone has no passcode, so Wordfob can't tell who you are. Set one in the iPhone's Settings."
        case .cannotSave, nil: nil
        }
    }
}

extension View {
    /// Leaves the screens unbuilt until the app was unlocked once, so a locked start has nothing to hide.
    func waitsForFirstUnlock(_ lock: AppLock) -> some View { modifier(FirstUnlock(lock: lock)) }
}

private struct FirstUnlock: ViewModifier {
    let lock: AppLock
    @State private var wasOpen = false

    func body(content: Content) -> some View {
        ZStack {
            Color(.band).ignoresSafeArea()
            if wasOpen || !lock.isLocked { content }
        }
        .onChange(of: lock.isLocked, initial: true) { if !lock.isLocked { wasOpen = true } }
    }
}
