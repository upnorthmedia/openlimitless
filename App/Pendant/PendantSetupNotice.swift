import PendantKit
import SwiftUI

/// Says when the app connects without the iPhone's accessory setup, and what that costs.
struct PendantSetupNotice: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        if let problem = model.setup?.problem {
            StatusLine(problem.text, systemImage: "exclamationmark.triangle")
            Button("Finish setup") { model.setUpPendant() }.buttonStyle(.bordered)
        }
    }
}

private extension PendantSetup.Problem {
    var text: String {
        switch self {
        case .stopsWhenSwipedAway:
            "Pendant setup isn't finished. Until it is, syncing stops when you swipe this app away."
        case .sheetDidNotOpen:
            "Pendant setup didn't open. This app is looking for your pendant without it."
        }
    }
}
