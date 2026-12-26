import SampleRecordings
import ServerKit
import SwiftUI

@main
struct PendantApp: App {
    @State private var model: AppModel
    @State private var server: ServerConnection
    @State private var samples = SampleMode()
    @Environment(\.scenePhase) private var scenePhase

    init() {
        SharedFiles.removeAll()
        let server = ServerConnection(
            storage: KeychainPairingStorage(),
            deviceName: UIDevice.current.name,
            appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        )
        _server = State(initialValue: server)
        _model = State(initialValue: AppModel(server: server))
        // Those on screen when the app was last ended.
        SampleRecordings.removeAll()
    }

    var body: some Scene {
        WindowGroup {
            MainTabs()
                .handlesPairingLinks()
                .forgetsTranscriptsWhenDisconnected()
                .followsSummaries()
                .showsSamples()
                .environment(samples)
                .environment(model)
                .environment(server)
                // iOS 26.5 forgets the catalog's accent color, and draws its own blue, in an app whose
                // scene has a `backgroundTask`.
                .tint(Color(.accent))
        }
        .onChange(of: scenePhase) {
            // Coming to the front starts a backup, which also asks whether the server still accepts this iPhone.
            model.backup?.isInForeground = scenePhase != .background
            switch scenePhase {
            case .active: model.cameToTheFront()
            case .background: model.wentToTheBackground()
            default: break
            }
        }
        .onChange(of: server.state) { model.backup?.start() }
        .backgroundTask(.urlSession(AppModel.uploadsIdentifier)) { [model] in await model.backup?.finishBackgroundUploads() }
    }
}
