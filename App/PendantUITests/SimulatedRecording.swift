import XCTest

/// The recordings the simulated pendant always holds. The pages come from how it is made, and not from the app,
/// so that a check of what the app deleted rests on nothing the app says: the speech is 587 packets each time it
/// is repeated, a page holds 72, and 20 pages without sound follow each recording.
@MainActor
enum SimulatedRecording: CaseIterable {
    /// The speech 9 times, 3 times, and 5 and 10 times with a pause between.
    case oldest, short, long

    /// Every page it has finished writing.
    static let pages = 100...381

    var pages: ClosedRange<Int> {
        switch self {
        case .oldest: 100...173
        case .short: 194...218
        case .long: 239...361
        }
    }

    /// As the app writes it.
    func length(in app: XCUIApplication) -> String {
        switch self {
        case .oldest: app.length(seconds: 106)
        case .short: app.length(seconds: 35)
        case .long: app.length(seconds: 176)
        }
    }
}
