import XCTest

/// The intent is the approved plan's "a widget showing pendant battery, last sync and backup state", with a switch,
/// and "nothing shows before unlock". The widget is on the simulator's own Home Screen, and stays there, because
/// XCTest takes 2 minutes to get through the menu that puts it there.
@MainActor
final class WidgetUITests: XCTestCase {
    private let app = XCUIApplication()
    private let system = XCUIApplication.system

    override func setUp() async throws {
        continueAfterFailure = false
        app.launchArguments = ["-SavedIn", UUID().uuidString]
        app.launch()
        app.forgetServer()
        // iOS asks an app for its widgets when the app starts. The start that follows the installation can come
        // before iOS knows that there are any, and then the icon's menu offers none until the next start.
        app.terminate()
        app.launch()
        app.syncPendant()
        placeWidget()
    }

    func testSaysHowThePendantIsUntilTheLockIsOn() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 15))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertFalse(pages.stored.isEmpty)
        XCUIDevice.shared.press(.home)
        for words in ["Battery 82 percent", "Today at", "Backed up"] { assertWidgetSays(words) }
        system.attachScreenshot(to: self, named: "Widget")

        FaceID.enroll()
        app.activate()
        app.turnOnLock()
        XCUIDevice.shared.press(.home)
        assertWidgetSays("Wordfob is locked")
        for words in ["Battery", "Today at", "Backed up"] { XCTAssertFalse(widget(saying: words).exists, words) }
        system.attachScreenshot(to: self, named: "Widget, locked")
    }

    func testSwitchedOffItSaysSo() {
        let toggle = app.switches["Widget"]
        app.bringIntoView(toggle)
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(toggle.wait(for: \.valueText, toEqual: "0", timeout: 15))
        // The next launch goes by what was saved, whatever it hears from the pendant.
        app.terminate()
        app.launch()
        app.syncPendant()
        app.show("Recordings")
        XCUIDevice.shared.press(.home)
        assertWidgetSays("Turned off in Wordfob's Settings")
        XCTAssertFalse(widget(saying: "Battery").exists)
        system.attachScreenshot(to: self, named: "Widget, off")

        widget(saying: "Turned off").tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Settings"].wait(for: \.isSelected, toEqual: true, timeout: 15))
        XCTAssertEqual(toggle.valueText, "0")
    }

    // MARK: Steps

    /// The app's icon turns into its widget from the menu it has on the Home Screen. Ends in the app.
    private func placeWidget() {
        XCUIDevice.shared.press(.home)
        let icon = system.icons["Wordfob"].firstMatch
        XCTAssertTrue(icon.waitForExistence(timeout: 10))
        if !icon.isWide {
            for _ in 1...3 where !icon.isHittable { system.swipeLeft() }
            icon.press(forDuration: 1.2)
            system.buttons["Medium-sized widget"].tap()
            XCTAssertTrue(icon.wait(for: \.isWide, toEqual: true, timeout: 15))
        }
        app.activate()
    }

    private func widget(saying words: String) -> XCUIElement {
        system.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    private func assertWidgetSays(_ words: String, line: UInt = #line) {
        XCTAssertTrue(widget(saying: words).waitForExistence(timeout: 20), words, line: line)
    }
}

private extension XCUIElement {
    /// An icon is about 64 points wide, and the smallest widget more than 100.
    var isWide: Bool { frame.width > 100 }
}
