import AppIntents
import Foundation
import PendantKit

/// The app's shortcuts, which Siri, Spotlight and the Shortcuts app show by themselves.
struct WordfobShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: SyncNow(),
            phrases: ["Sync \(.applicationName)", "Sync my pendant with \(.applicationName)"],
            shortTitle: "Sync now", systemImageName: "arrow.triangle.2.circlepath"
        )
        AppShortcut(
            intent: SearchRecordings(),
            phrases: ["Search \(.applicationName)", "Search recordings in \(.applicationName)"],
            shortTitle: "Search recordings", systemImageName: "magnifyingglass"
        )
        AppShortcut(
            intent: PlayLatestRecording(),
            phrases: ["Play the latest recording in \(.applicationName)", "Play my latest recording in \(.applicationName)"],
            shortTitle: "Play the latest", systemImageName: "play"
        )
    }
}

/// Runs without opening the app. iOS gives it about 30 seconds.
struct SyncNow: AppIntent {
    static let title: LocalizedStringResource = "Sync now"
    static let description = IntentDescription("Copies new recordings from your pendant to this iPhone.")

    @Dependency private var model: AppModel
    @Dependency private var extras: Extras

    @MainActor func perform() async throws -> some IntentResult & ProvidesDialog {
        try extras.checkShortcutsAreOn()
        let answer = await sync()
        // With the lock on, nothing is said outside the app, and how it went is about the pendant.
        if extras.lock.isOn { return .result(dialog: "Open Wordfob to see how the sync went.") }
        return .result(dialog: IntentDialog(try answer.get()))
    }

    @MainActor private func sync() async -> Result<LocalizedStringResource, ShortcutProblem> {
        // iOS may just have started the app, and the pendant takes a few seconds to connect.
        guard await wait(seconds: 10, until: { model.pendant.link == .connected }) else { return .failure(.notConnected) }
        let before = model.pendant.lastSyncedAt
        model.syncNow()
        var failure: String?
        let ended = await wait(seconds: 15) {
            if case .failed(let message) = model.pendant.sync { failure = message }
            return failure != nil || model.pendant.lastSyncedAt != before
        }
        if let failure { return .failure(.failed(FailureWords(failure).sentence)) }
        guard ended else { return .success("Your pendant is still syncing. It goes on by itself.") }
        if case .finished(let summary) = model.pendant.sync, summary.missingPages > 0 {
            return .success("Some audio didn't arrive. Sync again to retry.")
        }
        return .success("Your pendant is synced.")
    }

    @MainActor private func wait(seconds: Double, until isDone: () -> Bool) async -> Bool {
        let end = ContinuousClock.now + .seconds(seconds)
        while !isDone() {
            guard ContinuousClock.now < end, (try? await Task.sleep(for: .milliseconds(200))) != nil else { return false }
        }
        return true
    }
}

struct SearchRecordings: AppIntent {
    static let title: LocalizedStringResource = "Search recordings"
    static let description = IntentDescription("Finds what was said in your recordings.")
    static let openAppWhenRun = true

    @Parameter(title: "Words", requestValueDialog: "What do you want to find?") var words: String
    @Dependency private var extras: Extras

    static var parameterSummary: some ParameterSummary { Summary("Search recordings for \(\.$words)") }

    @MainActor func perform() async throws -> some IntentResult {
        try extras.checkShortcutsAreOn()
        extras.wanted = .search(words)
        return .result()
    }
}

struct PlayLatestRecording: AppIntent {
    static let title: LocalizedStringResource = "Play the latest recording"
    static let description = IntentDescription("Opens your newest recording and plays it.")
    static let openAppWhenRun = true

    @Dependency private var model: AppModel
    @Dependency private var extras: Extras

    @MainActor func perform() async throws -> some IntentResult {
        try extras.checkShortcutsAreOn()
        // A locked app doesn't say whether there is one.
        if !extras.lock.isLocked, model.hasReadRecordings, model.latestPlayable == nil { throw ShortcutProblem.noRecordings }
        extras.wanted = .recording(.latest)
        return .result()
    }
}

enum ShortcutProblem: Error, CustomLocalizedStringResourceConvertible {
    case off, notConnected, noRecordings
    case failed(String)

    var localizedStringResource: LocalizedStringResource {
        switch self {
        case .off: "Shortcuts are off. Turn them on in Wordfob's Settings."
        case .notConnected: "Your pendant isn't connected. Keep it near this iPhone, then try again."
        case .noRecordings: "There is no recording to play yet."
        case .failed(let sentence): "\(sentence)"
        }
    }
}

private extension Extras {
    func checkShortcutsAreOn() throws {
        if !shortcutsAreOn { throw ShortcutProblem.off }
    }
}
