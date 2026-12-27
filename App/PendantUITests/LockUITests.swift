import XCTest

/// The intent is the roadmap's "Face ID lock" and the approved plan's words for it: it "hides recordings until
/// the person unlocks" and "must fail closed: the app switcher snapshot is covered, and nothing shows before
/// unlock".
@MainActor
final class LockUITests: XCTestCase {
    private let app = XCUIApplication()
    private let folder = UUID().uuidString
    private var recording: XCUIElement { app.staticTexts[app.length(seconds: 176)].firstMatch }

    override func setUp() async throws {
        continueAfterFailure = false
        FaceID.enroll()
        open()
        app.syncPendant()
    }

    func testHidesTheRecordingsUntilItsOwnerUnlocks() throws {
        XCTAssertEqual(app.lockSwitch.value as? String, "0")
        app.turnOnLock()
        app.attachScreenshot(to: self, named: "Settings, lock on")
        app.show("Recordings")
        XCTAssertTrue(recording.waitForExistence(timeout: 5))

        XCUIDevice.shared.press(.home)
        app.activate()
        try assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 5))

        // The keyboard, and what somebody was typing.
        app.forgetServer()
        app.textFields["Address"].tap()
        app.typeText("my-computer")
        XCUIDevice.shared.press(.home)
        app.activate()
        try assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertEqual(app.textFields["Address"].valueText, "my-computer")

        app.terminate()
        app.launch()
        try assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 5))
    }

    func testAFailedUnlockShowsNothing() throws {
        app.turnOnLock()
        app.terminate()
        app.launch()
        try assertOnlyTheCoverShows()
        strangerLooks()
        app.attachScreenshot(to: self, named: "A stranger's face")
        try assertOnlyTheCoverShows()
        XCUIApplication.system.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(app.buttons["Unlock Wordfob"].wait(for: \.isEnabled, toEqual: true, timeout: 5))
        try assertOnlyTheCoverShows()
        app.attachScreenshot(to: self, named: "Locked")

        app.buttons["Unlock Wordfob"].tap()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 5))
    }

    func testOnlyItsOwnerTurnsItOff() {
        app.turnOnLock()
        app.lockSwitch.switches.firstMatch.tap()
        strangerLooks()
        XCUIApplication.system.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(app.lockSwitch.wait(for: \.isEnabled, toEqual: true, timeout: 5))
        XCTAssertEqual(app.lockSwitch.value as? String, "1")
    }

    /// iOS takes the picture for the app switcher as the app leaves the front.
    func testTheAppSwitcherShowsOnlyTheCover() throws {
        app.turnOnLock()
        app.show("Recordings")
        recording.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        let title = app.pageTitle
        let system = XCUIApplication.system
        system.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.999)).press(
            forDuration: 0.1, thenDragTo: system.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.45)),
            withVelocity: .slow, thenHoldForDuration: 1
        )
        // The app's card starts at the edge, and this brings it to the middle.
        system.swipeLeft()
        let words = try system.writtenOnScreen().map(\.string).joined(separator: "\n")
        system.attachScreenshot(to: self, named: "App switcher")
        XCTAssertTrue(words.contains("Wordfob is locked"), words)
        for hidden in [title, "Recordings", "Play"] { XCTAssertFalse(words.contains(hidden), words) }
    }

    func testAPageOverTheAppAndALinkWaitBehindTheCover() throws {
        let link = URL(string: "wordfob://pair?server=http%3A%2F%2Flocalhost%3A9&code=Kx7Qw9Tb")!
        app.turnOnLock()
        // iOS takes the app out of the front to open it.
        app.open(link)
        try assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 5))
        XCUIDevice.shared.press(.home)
        app.activate()
        try assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.navigationBars["Pairing link"].exists)

        // The link itself can also be what starts the app. The second one is as a reminder keeps it.
        let moment = URL(string: "wordfob://recording/1/1/1/0/")!
        for (link, page) in [(link, app.navigationBars["Pairing link"]), (moment, app.alerts["This recording isn't on this iPhone"])] {
            app.terminate()
            app.open(link)
            try assertOnlyTheCoverShows()
            app.unlock()
            XCTAssertTrue(page.waitForExistence(timeout: 5), link.absoluteString)
        }
        // The same with a dialog open.
        XCUIDevice.shared.press(.home)
        app.activate()
        try assertOnlyTheCoverShows()
    }

    /// iOS can't tell anyone apart without a passcode, so neither can the app.
    func testWithoutAPasscodeItCannotBeTurnedOnAndDoesNotOpen() throws {
        open("-NoPasscode")
        app.show("Settings")
        app.bringIntoView(app.lockSwitch)
        app.lockSwitch.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Set a passcode in the iPhone's Settings first."].waitForExistence(timeout: 5))
        XCTAssertEqual(app.lockSwitch.value as? String, "0")
        app.attachScreenshot(to: self, named: "No passcode, Settings")

        open()
        app.turnOnLock()
        open("-NoPasscode")
        let words = "This iPhone has no passcode, so Wordfob can't tell who you are. Set one in the iPhone's Settings."
        XCTAssertTrue(app.staticTexts[words].waitForExistence(timeout: 5))
        app.buttons["Unlock Wordfob"].tap()
        try assertOnlyTheCoverShows(saying: words)
        app.attachScreenshot(to: self, named: "No passcode, locked")
    }

    // MARK: Steps

    private func open(_ arguments: String...) {
        app.terminate()
        app.launchArguments = ["-SavedIn", folder] + arguments
        app.launch()
    }

    private func strangerLooks(line: UInt = #line) {
        let cancel = XCUIApplication.system.buttons["Cancel"].firstMatch
        for _ in 0..<20 where !cancel.exists {
            FaceID.sees(owner: false)
            _ = cancel.waitForExistence(timeout: 1)
        }
        XCTAssertTrue(cancel.exists, "iOS didn't refuse the face", line: line)
    }

    private func assertOnlyTheCoverShows(saying more: String..., line: UInt = #line) throws {
        XCTAssertTrue(app.staticTexts["Wordfob is locked"].waitForExistence(timeout: 5), line: line)
        let said = Set(app.everythingSaid)
        XCTAssertEqual(said.subtracting(["Wordfob", "Wordfob is locked", "Lock", "Unlock Wordfob"]), Set(more), line: line)
        // What is only drawn isn't in the tree.
        let words = try app.writtenOnScreen().map(\.string).joined(separator: "\n")
        for hidden in ["Recordings", "Settings", " min", " sec", "Pairing"] where !more.contains(where: { $0.contains(hidden) }) {
            XCTAssertFalse(words.contains(hidden), words, line: line)
        }
    }
}
