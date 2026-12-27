import XCTest

/// The intent is the roadmap's "Face ID lock" and the approved plan's words for it: it "hides recordings until
/// the person unlocks" and "must fail closed: the app switcher snapshot is covered, and nothing shows before
/// unlock".
@MainActor
final class LockUITests: XCTestCase {
    private let app = XCUIApplication()
    private let folder = UUID().uuidString
    private let pairingLink = URL(string: "wordfob://pair?server=http%3A%2F%2Flocalhost%3A9&code=Kx7Qw9Tb")!
    /// As a reminder keeps it, for a recording that is on another iPhone.
    private let missingMoment = URL(string: "wordfob://recording/1/1/1/0/")!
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
        XCTAssertTrue(recording.waitForExistence(timeout: 15))

        XCUIDevice.shared.press(.home)
        app.activate()
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 15))

        // The keyboard, and what somebody was typing.
        app.forgetServer()
        app.textFields["Address"].tap()
        app.typeText("my-computer")
        XCUIDevice.shared.press(.home)
        app.activate()
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertEqual(app.textFields["Address"].valueText, "my-computer")

        app.terminate()
        app.launch()
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 15))
    }

    func testAFailedUnlockShowsNothing() throws {
        app.turnOnLock()
        app.terminate()
        app.launch()
        try app.assertOnlyTheCoverShows()
        FaceID.refusesAStranger()
        app.attachScreenshot(to: self, named: "A stranger's face")
        try app.assertOnlyTheCoverShows()
        XCUIApplication.system.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(app.buttons["Unlock Wordfob"].wait(for: \.isEnabled, toEqual: true, timeout: 15))
        try app.assertOnlyTheCoverShows()
        app.attachScreenshot(to: self, named: "Locked")

        app.buttons["Unlock Wordfob"].tap()
        app.unlock()
        XCTAssertTrue(recording.waitForExistence(timeout: 15))
    }

    func testOnlyItsOwnerTurnsItOff() {
        app.turnOnLock()
        app.failToTurnOffLock()
    }

    /// iOS takes the picture for the app switcher as the app leaves the front.
    func testTheAppSwitcherShowsOnlyTheCover() throws {
        app.turnOnLock()
        app.show("Recordings")
        recording.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 15))
        try assertAppSwitcherHides([app.pageTitle, "Recordings", "Play"], picture: "App switcher")
        app.goBack()

        // A keyboard, a page over the app and a dialog each have a layer of their own.
        app.forgetServer()
        app.textFields["Address"].tap()
        app.typeText("my-computer")
        try assertAppSwitcherHides(["my-computer", "Address", "Connect to server"], picture: "App switcher, keyboard")

        app.open(pairingLink)
        app.unlock()
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 15))
        try assertAppSwitcherHides(["Pairing", "localhost", "Connect to server"], picture: "App switcher, page")
        app.buttons["Cancel"].tap()

        app.open(missingMoment)
        app.unlock()
        XCTAssertTrue(app.alerts["This recording isn't on this iPhone"].waitForExistence(timeout: 15))
        try assertAppSwitcherHides(["This recording"], picture: "App switcher, dialog")
    }

    /// A pendant from before the app could set one up is offered to iOS once, and its page for that would lie
    /// over the cover. A simulator can't show that page: here iOS refuses it, and the app says what that costs.
    func testOffersToSetUpThePendantAfterTheUnlock() throws {
        app.turnOnLock()
        open("-PendantSetupRefusedOnce")
        try app.assertOnlyTheCoverShows()
        app.unlock()
        app.show("Settings")
        let notice = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'syncing stops when you swipe'")).firstMatch
        XCTAssertTrue(notice.waitForExistence(timeout: 10))
    }

    func testAPageOverTheAppAndALinkWaitBehindTheCover() throws {
        app.turnOnLock()
        openFromOutside(pairingLink)
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 15))
        XCUIDevice.shared.press(.home)
        app.activate()
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.navigationBars["Pairing link"].exists)

        // The link itself can also be what starts the app.
        let dialog = app.alerts["This recording isn't on this iPhone"]
        for (link, page) in [(pairingLink, app.navigationBars["Pairing link"]), (missingMoment, dialog)] {
            app.terminate()
            app.open(link)
            try app.assertOnlyTheCoverShows()
            app.unlock()
            XCTAssertTrue(page.waitForExistence(timeout: 15), link.absoluteString)
        }
        // The same with a dialog open.
        XCUIDevice.shared.press(.home)
        app.activate()
        try app.assertOnlyTheCoverShows()
    }

    /// The samples are a page over the whole app, and a link is always about what lies under them.
    func testCoversTheSamplesAndLeavesThemForALink() throws {
        app.turnOnLock()
        // The cover's window stays from here on, and the samples hide the app's from VoiceOver.
        XCUIDevice.shared.press(.home)
        app.activate()
        app.unlock()

        let open = app.buttons["Try sample recordings"]
        let leave = app.buttons["Leave samples"]
        app.bringIntoView(open)
        open.tap()
        XCTAssertTrue(leave.waitForExistence(timeout: 15))
        app.show("Settings")
        XCTAssertTrue(app.buttons["Who gets your words"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.lockSwitch.exists)
        XCUIDevice.shared.press(.home)
        app.activate()
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(leave.exists)

        openFromOutside(URL(string: "wordfob://settings")!)
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(leave.waitForNonExistence(timeout: 15))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)

        app.bringIntoView(open)
        open.tap()
        XCTAssertTrue(leave.waitForExistence(timeout: 15))
        let samples = try samplePages()
        XCTAssertFalse(samples.isEmpty)
        openFromOutside(pairingLink)
        // Anyone can open a link. What it changes behind the cover shows only in the app's files.
        FaceID.refusesAStranger()
        XCUIApplication.system.buttons["Cancel"].firstMatch.tap()
        let unlock = app.buttons["Unlock Wordfob"]
        XCTAssertTrue(unlock.wait(for: \.isEnabled, toEqual: true, timeout: 15))
        try app.assertOnlyTheCoverShows()
        XCTAssertEqual(try samplePages(), samples)
        unlock.tap()
        app.unlock()
        let question = app.navigationBars["Pairing link"]
        XCTAssertTrue(question.waitForExistence(timeout: 15))
        XCTAssertFalse(leave.exists)
        question.buttons["Cancel"].tap()
        XCTAssertTrue(question.waitForNonExistence(timeout: 15))
        // It asks once, and not again with the next unlock.
        XCUIDevice.shared.press(.home)
        app.activate()
        app.unlock()
        XCTAssertFalse(question.waitForExistence(timeout: 3))
    }

    /// iOS can't tell anyone apart without a passcode, so neither can the app.
    func testWithoutAPasscodeItCannotBeTurnedOnAndDoesNotOpen() throws {
        open("-NoPasscode")
        app.show("Settings")
        app.bringIntoView(app.lockSwitch)
        app.lockSwitch.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Set a passcode in the iPhone's Settings first."].waitForExistence(timeout: 15))
        XCTAssertEqual(app.lockSwitch.value as? String, "0")
        app.attachScreenshot(to: self, named: "No passcode, Settings")

        open()
        app.turnOnLock()
        open("-NoPasscode")
        let words = "This iPhone has no passcode, so Wordfob can't tell who you are. Set one in the iPhone's Settings."
        XCTAssertTrue(app.staticTexts[words].waitForExistence(timeout: 15))
        app.buttons["Unlock Wordfob"].tap()
        try app.assertOnlyTheCoverShows(saying: words)
        app.attachScreenshot(to: self, named: "No passcode, locked")
    }

    // MARK: Steps

    private func open(_ arguments: String...) {
        app.terminate()
        app.launchArguments = ["-SavedIn", folder] + arguments
        app.launch()
    }

    /// Each time the samples open, they are in a new folder, and it goes when they close.
    private func samplePages() throws -> [URL] {
        try app.files(in: "tmp/Samples").filter { $0.lastPathComponent == "pages.sqlite" }
    }

    /// As a tap on the widget does. The app's own `open` starts it afresh, without what was on its screen.
    private func openFromOutside(_ link: URL) {
        XCUIDevice.shared.press(.home)
        XCUIDevice.shared.system.open(link)
    }

    /// Ends in the unlocked app, as it was left.
    private func assertAppSwitcherHides(_ hidden: [String], picture: String, line: UInt = #line) throws {
        let system = XCUIApplication.system
        system.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.999)).press(
            forDuration: 0.1, thenDragTo: system.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.45)),
            withVelocity: .slow, thenHoldForDuration: 1
        )
        // The app's card starts at the edge, and this brings it to the middle.
        system.swipeLeft()
        let words = try system.writtenOnScreen().map(\.string).joined(separator: "\n")
        system.attachScreenshot(to: self, named: picture)
        XCTAssertTrue(words.contains("Wordfob is locked"), words, line: line)
        for word in hidden { XCTAssertFalse(words.contains(word), words, line: line) }
        // From here the app was never in the background, so it is there again without a question.
        app.activate()
        XCTAssertTrue(app.staticTexts["Wordfob is locked"].waitForNonExistence(timeout: 15), line: line)
    }
}
