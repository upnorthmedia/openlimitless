import SwiftUI

/// iOS's own switch in its own green. It draws the knob in white, which is 1.15:1 on the accent in dark mode.
struct SwitchInGreen: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration).toggleStyle(.switch).tint(.green)
    }
}
