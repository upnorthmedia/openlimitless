import XCTest

/// Turns the simulator's volume to 0 while the tests run, and back afterwards, because the recordings they
/// play come out of the Mac's speakers. XCTest makes one before the first test, as the bundle's principal class.
final class SilentSimulator: NSObject, XCTestObservation {
    /// The simulator's own settings, which every app in it follows. An iPhone has none.
    private let settings = ProcessInfo.processInfo.environment["SIMULATOR_AUDIO_SETTINGS_PATH"].map { URL(filePath: $0) }
    private var volumeBefore: Any?

    override init() {
        super.init()
        volumeBefore = setVolume(0)
        XCTestObservationCenter.shared.addTestObserver(self)
    }

    func testBundleDidFinish(_ testBundle: Bundle) {
        guard let volumeBefore else { return }
        // A test that failed can leave the app playing, which would be heard from here on.
        MainActor.assumeIsolated { XCUIApplication().terminate() }
        setVolume(volumeBefore)
    }

    /// Returns the volume it replaced.
    @discardableResult
    private func setVolume(_ volume: Any) -> Any? {
        guard let settings else { return nil }
        guard let saved = NSMutableDictionary(contentsOf: settings), let before = saved["sim_volume"] else {
            fatalError("The simulator's volume is not in \(settings.path()), so the tests would be heard")
        }
        saved["sim_volume"] = volume
        do { try saved.write(to: settings) } catch { fatalError("Could not silence the simulator: \(error)") }
        return before
    }
}
