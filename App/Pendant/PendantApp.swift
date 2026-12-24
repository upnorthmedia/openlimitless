import SwiftUI

@main
struct PendantApp: App {
    @State private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            HomeView()
                .environment(model)
        }
        .onChange(of: scenePhase) {
            if scenePhase == .active { model.syncIfConnected() }
        }
    }
}
