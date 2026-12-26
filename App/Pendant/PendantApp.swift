import ServerKit
import SwiftUI

@main
struct PendantApp: App {
    @State private var model: AppModel
    @State private var server: ServerConnection
    @Environment(\.scenePhase) private var scenePhase

    init() {
        let server = ServerConnection(
            storage: KeychainPairingStorage(),
            deviceName: UIDevice.current.name,
            appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        )
        _server = State(initialValue: server)
        _model = State(initialValue: AppModel(server: server))
    }

    var body: some Scene {
        WindowGroup {
            HomeView()
                .handlesPairingLinks()
                .forgetsTranscriptsWhenDisconnected()
                .environment(model)
                .environment(server)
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
