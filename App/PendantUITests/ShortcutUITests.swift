import XCTest

/// The intent is the approved plan's "Siri shortcuts through App Intents (sync now, search recordings, play the
/// latest)", run by Apple's own Shortcuts app, and that "nothing shows before unlock".
///
/// Each runs from a new shortcut made of the app's action. From iOS 26.5 on, the simulator refuses every app's
/// ready-made ones with "Unable to run App Shortcut", Apple's sample included (FB23504349). An iPhone runs them.
@MainActor
final class ShortcutUITests: XCTestCase {
    private let app = XCUIApplication()
    private let shortcuts = XCUIApplication(bundleIdentifier: "com.apple.shortcuts")
    private let system = XCUIApplication.system
    private let folder = UUID().uuidString

    override func setUp() async throws {
        continueAfterFailure = false
        app.launchArguments = ["-SavedIn", folder]
        app.launch()
        app.syncPendant()
    }

    override func tearDown() async throws { putAnswerAway() }

    func testSyncNowSyncsWithoutOpeningTheApp() {
        run("Sync now")
        assertShortcutsSay("Your pendant is synced.", picture: "Sync now")
        XCTAssertNotEqual(app.state, .runningForeground)
        app.activate()
        app.bringIntoView(app.buttons["Sync history"])
        app.buttons["Sync history"].tap()
        // Opening the app has synced once more since.
        let syncs = app.descendants(matching: .any).matching(identifier: "sync")
        XCTAssertTrue(syncs.matching(NSPredicate(format: "label CONTAINS 'Sync now'")).firstMatch.waitForExistence(timeout: 5))
    }

    func testSearchRecordingsAsksWhatToFindAndFindsIt() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.staticTexts[app.length(seconds: 176)].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        app.goBack()
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked) }

        run("Search recordings")
        XCTAssertTrue(answer("What do you want to find?").waitForExistence(timeout: 10))
        system.textFields.firstMatch.typeText("dentist")
        system.buttons["Done"].firstMatch.tap()
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "Search recordings")
    }

    func testPlayTheLatestPlaysTheNewestRecording() {
        run("Play the latest recording")
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 10))
        // The newest demo recording is the only one this long.
        XCTAssertTrue(app.staticTexts["2:56"].exists)
        app.attachScreenshot(to: self, named: "Play the latest")
    }

    func testWithoutAPendantOrARecordingTheySaySo() {
        app.terminate()
        app.launchArguments = ["-SavedIn", UUID().uuidString]
        app.launch()
        run("Sync now")
        assertShortcutsSay("Your pendant isn't connected. Keep it near this iPhone, then try again.", picture: "No pendant")

        app.activate()
        app.show("Settings")
        run("Play the latest recording")
        // Recordings, which says that there are none and why.
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Recordings"].wait(for: \.isSelected, toEqual: true, timeout: 5))
        XCTAssertTrue(app.staticTexts["Not connected"].exists)
    }

    func testBehindTheLockTheyWaitOrSayNothing() {
        FaceID.enroll()
        app.turnOnLock()
        run("Sync now")
        assertShortcutsSay("Open Wordfob to see how the sync went.", picture: "Sync now behind the lock")

        run("Play the latest recording")
        XCTAssertTrue(app.staticTexts["Wordfob is locked"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Pause"].exists)
        app.unlock()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 10))
    }

    func testSwitchedOffTheySayWhereToTurnThemOn() {
        let toggle = app.switches["Siri and shortcuts"]
        app.bringIntoView(toggle)
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(toggle.wait(for: \.valueText, toEqual: "0", timeout: 5))
        // iOS starts the app again to run it, so this is the saved choice.
        app.terminate()
        run("Sync now")
        assertShortcutsSay("Shortcuts are off. Turn them on in Wordfob's Settings.", picture: "Shortcuts are off")

        run("Play the latest recording")
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Settings"].wait(for: \.isSelected, toEqual: true, timeout: 5))
        XCTAssertEqual(toggle.valueText, "0")
        app.attachScreenshot(to: self, named: "Shortcuts are off, in the app")
    }

    // MARK: Steps

    private func run(_ action: String, line: UInt = #line) {
        shortcuts.terminate()
        shortcuts.launch()
        shortcuts.buttons["Create Shortcut"].firstMatch.tap()
        let field = shortcuts.searchFields["Search Actions"]
        XCTAssertTrue(field.waitForExistence(timeout: 10), line: line)
        field.tap()
        field.typeText("Wordfob")
        let found = shortcuts.cells[action]
        XCTAssertTrue(found.waitForExistence(timeout: 10), "Shortcuts has no \(action)", line: line)
        found.tap()
        let play = shortcuts.buttons["play"].firstMatch
        XCTAssertTrue(play.waitForExistence(timeout: 5), line: line)
        play.tap()
    }

    /// iOS itself shows what a shortcut asks and answers, over whatever app is open.
    private func answer(_ words: String) -> XCUIElement {
        system.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    private func assertShortcutsSay(_ words: String, picture: String, line: UInt = #line) {
        // A sync gets 25 seconds to connect and end.
        XCTAssertTrue(answer(words).waitForExistence(timeout: 40), words, line: line)
        system.attachScreenshot(to: self, named: picture)
        putAnswerAway()
    }

    /// Without this it covers the top of the screen in every test after this one.
    private func putAnswerAway() {
        for button in [system.buttons["Done"], system.buttons["OK"]] where button.exists { button.tap() }
    }
}
