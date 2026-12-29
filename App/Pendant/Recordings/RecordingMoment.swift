import Foundation
import PendantKit

/// A recording that opens and plays from the second something was said.
struct RecordingMoment: Hashable {
    let recording: Recording
    let milliseconds: Int
}

/// The same from a link, which opens there and leaves playing to the person: a link can be pressed anywhere, and any app
/// or web page can hold one.
struct LinkedMoment: Hashable {
    let moment: RecordingMoment
    /// Pressing the same link again goes back to its second.
    let id = UUID()
}
