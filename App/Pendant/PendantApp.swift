import ServerKit
import SwiftUI

@main
struct PendantApp: App {
    @State private var model = AppModel()
    @State private var server = ServerConnection(
        storage: KeychainPairingStorage(),
        deviceName: UIDevice.current.name,
        appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    )
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            HomeView()
                .handlesPairingLinks()
                .forgetsTranscriptsWhenDisconnected()
                .environment(model)
                .environment(server)
        }
        .onChange(of: scenePhase) {
            guard scenePhase == .active else { return }
            model.syncIfConnected()
            Task { await server.check() }
        }
    }
}
