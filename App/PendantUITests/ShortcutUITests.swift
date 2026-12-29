import notify
import XCTest

/// The intent is the approved plan's "Siri shortcuts through App Intents (sync now, search recordings, play the
/// latest)", run by Apple's own Shortcuts app, and that "nothing shows before unlock".
///
/// Each runs from a new shortcut made of the app's action. From iOS 26.5 on, the simulator refuses every app's
/// ready-made ones with "Unable to run App Shortcut", Apple's sample included (FB23504349). An iPhone runs them.
@MainActor
final class ShortcutUITests: UITestCase {
    private let app = XCUIApplication()
    private static let shortcuts = XCUIApplication(bundleIdentifier: "com.apple.shortcuts")
    private let shortcuts = ShortcutUITests.shortcuts
    private let system = XCUIApplication.system
    private let folder = UUID().uuidString

    override func start() {
        app.launchArguments = ["-SavedIn", folder]
        app.launch()
        app.syncPendant()
    }

    override func finish() { Self.putAnswerAway() }

    func testSyncNowSyncsWithoutOpeningTheApp() throws {
        run("Sync now")
        try assertShortcutsSay("Your pendant is synced.", picture: "Sync now")
        XCTAssertNotEqual(app.state, .runningForeground)
        app.activate()
        app.bringIntoView(app.buttons["Sync history"])
        app.buttons["Sync history"].tap()
        // Opening the app has synced once more since.
        let syncs = app.descendants(matching: .any).matching(identifier: "sync")
        XCTAssertTrue(syncs.matching(NSPredicate(format: "label CONTAINS 'Sync now'")).firstMatch.waitForExistence(timeout: 15))
    }

    func testSearchRecordingsAsksWhatToFindAndFindsIt() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.staticTexts[app.length(seconds: 176)].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 15))
        app.goBack()
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked) }

        search(for: "dentist")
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

    func testWithoutAPendantOrARecordingTheySaySo() throws {
        app.terminate()
        app.launchArguments = ["-SavedIn", UUID().uuidString]
        app.launch()
        run("Sync now")
        try assertShortcutsSay("Your pendant isn't connected. Keep it near this iPhone, then try again.", picture: "No pendant")

        app.activate()
        app.show("Settings")
        run("Play the latest recording")
        // Recordings, which says that there are none and why.
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 30))
        XCTAssertTrue(app.tabBars.buttons["Recordings"].wait(for: \.isSelected, toEqual: true, timeout: 15))
        XCTAssertTrue(app.staticTexts["Not connected"].exists)
    }

    func testBehindTheLockTheyWaitOrSayNothing() throws {
        let server = try StandInServer()
        app.connect(to: server)
        FaceID.enroll()
        app.turnOnLock()
        run("Sync now")
        try assertShortcutsSay("Open Wordfob to see how the sync went.", picture: "Sync now behind the lock")

        search(for: "dentist")
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.searchFields.firstMatch.waitForExistence(timeout: 15))
        XCTAssertEqual(app.searchFields.firstMatch.valueText, "dentist")

        run("Play the latest recording")
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 10))
    }

    /// Somebody can leave the app while it still gets the audio ready.
    func testARecordingStartsOnlyOnceTheAppIsUnlocked() throws {
        FaceID.enroll()
        app.turnOnLock()
        // The audio is ready when this test says so, however long the steps before take on a slow Mac.
        var sound: Int32 = 0
        notify_register_check("com.upnorthmedia.wordfob.soundReady", &sound)
        notify_set_state(sound, 0)
        defer { notify_cancel(sound) }
        app.terminate()
        app.launchArguments += ["-AudioWaits", "YES"]
        app.launch()
        app.unlock()
        run("Play the latest recording")
        app.unlock()
        XCTAssertTrue(app.descendants(matching: .any)["Opening recording"].waitForExistence(timeout: 15))
        XCUIDevice.shared.press(.home)
        // A slow Mac can carry out the press half a minute late, which would send the reopened app away again.
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 60) || app.state == .runningBackgroundSuspended)
        app.activate()
        try app.assertOnlyTheCoverShows()
        notify_set_state(sound, 1)
        // Audio that started behind the cover would be far along by the end of this.
        _ = XCTWaiter.wait(for: [XCTestExpectation()], timeout: 20)
        try app.assertOnlyTheCoverShows()
        app.unlock()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 15))
        XCTAssertLessThan(try app.seconds(app.staticTexts["elapsed"].label), 6)
    }

    func testSwitchedOffTheySayWhereToTurnThemOn() throws {
        let toggle = app.switches["Siri and shortcuts"]
        app.bringIntoView(toggle)
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(toggle.wait(for: \.valueText, toEqual: "0", timeout: 15))
        // The next launch goes by what was saved.
        app.terminate()
        app.launch()
        run("Sync now")
        try assertShortcutsSay("Shortcuts are off. Turn them on in Wordfob's Settings.", picture: "Shortcuts are off")

        app.activate()
        app.show("Recordings")
        run("Play the latest recording")
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Settings"].wait(for: \.isSelected, toEqual: true, timeout: 15))
        XCTAssertEqual(toggle.valueText, "0")
        app.attachScreenshot(to: self, named: "Shortcuts are off, in the app")
    }

    // MARK: Steps

    private func run(_ action: String, line: UInt = #line) {
        if !Self.hasListedActions { listActions(line: line) }
        openNewShortcut(line: line)
        XCTAssertTrue(shortcuts.cells.firstMatch.waitForExistence(timeout: 180), "Shortcuts lists no actions", line: line)
        let field = shortcuts.searchFields["Search Actions"]
        field.tap()
        let typing = shortcuts.searchFields.matching(NSPredicate(format: "hasKeyboardFocus == true")).firstMatch
        XCTAssertTrue(typing.waitForExistence(timeout: 180), line: line)
        field.typeText("Wordfob")
        let found = shortcuts.cells[action]
        XCTAssertTrue(found.waitForExistence(timeout: 180), "Shortcuts has no \(action)", line: line)
        found.tap()
        let play = shortcuts.buttons["play"].firstMatch
        XCTAssertTrue(play.waitForExistence(timeout: 60), line: line)
        play.tap()
    }

    private static var hasListedActions = false

    /// On its first use, Shortcuts builds its list of actions, which takes minutes on a slow Mac. Meanwhile it
    /// can leave a question about its screen unanswered, which fails the test, so the list is read off the
    /// screen. It can also ignore a tap just after, so the steps after this one open it afresh.
    private func listActions(line: UInt) {
        openNewShortcut(line: line)
        let deadline = Date.now + 600
        var screen = ""
        repeat {
            _ = XCTWaiter.wait(for: [XCTestExpectation()], timeout: 5)
            screen = (try? system.writtenOnScreen().map(\.string).joined()) ?? ""
        } while !screen.contains("Send Message") && .now < deadline
        XCTAssertTrue(screen.contains("Send Message"), "Shortcuts lists no actions", line: line)
        Self.hasListedActions = true
    }

    private func openNewShortcut(line: UInt) {
        shortcuts.terminate()
        shortcuts.launch()
        let create = shortcuts.buttons["Create Shortcut"].firstMatch
        XCTAssertTrue(create.waitForExistence(timeout: 60), line: line)
        create.tap()
    }

    private func search(for words: String, line: UInt = #line) {
        run("Search recordings", line: line)
        let question = NSPredicate(format: "label CONTAINS 'What do you want to find?'")
        XCTAssertTrue(system.descendants(matching: .any).matching(question).firstMatch.waitForExistence(timeout: 10), line: line)
        system.textFields.firstMatch.typeText(words)
        system.buttons["Done"].firstMatch.tap()
    }

    /// Reads the screen as a person does. An answer can be found in the tree while it still moves into its place
    /// and other words show through it.
    private func assertShortcutsSay(_ words: String, picture: String, line: UInt = #line) throws {
        func letters(_ text: String) -> String { text.filter(\.isLetter) }
        // A sync gets 25 seconds to connect and end.
        let deadline = Date.now + 40
        var screen = "", before = ""
        repeat {
            before = screen
            screen = letters(try system.writtenOnScreen().map(\.string).joined())
        } while !(screen == before && screen.contains(letters(words))) && .now < deadline
        system.attachScreenshot(to: self, named: picture)
        XCTAssertTrue(screen.contains(letters(words)), "\(words) isn't in \(screen)", line: line)
        Self.putAnswerAway()
    }

    /// Without this it covers the top of the screen in every test after this one.
    private static func putAnswerAway() {
        let system = XCUIApplication.system
        for button in [system.buttons["Done"], system.buttons["OK"]] where button.exists { button.tap() }
        let ok = shortcuts.alerts.buttons["OK"]
        if shortcuts.state == .runningForeground, ok.exists { ok.tap() }
    }
}
