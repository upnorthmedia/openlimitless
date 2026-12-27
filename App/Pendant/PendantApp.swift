import AppIntents
import SampleRecordings
import ServerKit
import SwiftUI

@main
struct PendantApp: App {
    @State private var model: AppModel
    @State private var server: ServerConnection
    @State private var samples = SampleMode()
    @State private var extras: Extras
    @Environment(\.scenePhase) private var scenePhase

    init() {
        SharedFiles.removeAll()
        SoundFiles().removeAll()
        let server = ServerConnection(
            storage: KeychainPairingStorage(),
            deviceName: UIDevice.current.name,
            appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        )
        _server = State(initialValue: server)
        let model = AppModel(server: server)
        _model = State(initialValue: model)
        let extras = Extras(model: model, server: server)
        _extras = State(initialValue: extras)
        // iOS can start the app only to run a shortcut, which asks for these right after.
        AppDependencyManager.shared.add(dependency: model)
        AppDependencyManager.shared.add(dependency: extras)
        // Those on screen when the app was last ended.
        SampleRecordings.removeAll()
    }

    var body: some Scene {
        WindowGroup {
            MainTabs()
                .waitsForFirstUnlock(extras.lock)
                // Out here, because a locked start has no screens yet that could keep the link for later.
                // `handlesPairingLinks` gets every link too.
                .onOpenURL { url in
                    if let wanted = Extras.Wanted(url) { extras.wanted = wanted }
                }
                .handlesPairingLinks()
                .forgetsTranscriptsWhenDisconnected()
                .followsSummaries()
                .showsSamples()
                .environment(samples)
                .environment(model)
                .environment(server)
                .environment(extras)
                // iOS 26.5 forgets the catalog's accent color, and draws its own blue, in an app whose
                // scene has a `backgroundTask`.
                .tint(Color(.accent))
                .toggleStyle(SwitchInGreen())
        }
        .onChange(of: scenePhase) {
            // Coming to the front starts a backup, which also asks whether the server still accepts this iPhone.
            model.backup?.isInForeground = scenePhase != .background
            switch scenePhase {
            case .active:
                model.cameToTheFront()
                Task { await extras.lookWhetherAlertsAreAllowed() }
            case .background: model.wentToTheBackground()
            default: break
            }
        }
        .onChange(of: extras.lock.isCovering) { model.setUpIfDue() }
        .onChange(of: server.state) { model.backup?.start() }
        .backgroundTask(.urlSession(AppModel.uploadsIdentifier)) { [model] in await model.backup?.finishBackgroundUploads() }
    }
}
