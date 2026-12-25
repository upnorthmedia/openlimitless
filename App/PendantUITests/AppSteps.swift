import XCTest

/// Steps that several tests take through the app.
extension XCUIApplication {
    func openServerScreen() {
        let row = buttons.matching(NSPredicate(format: "label BEGINSWITH 'Server'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(navigationBars["Server"].waitForExistence(timeout: 5))
    }

    /// - Parameter asked: runs while the app asks whether to go on.
    func disconnect(_ title: String, asked: () -> Void = {}) {
        buttons[title].tap()
        XCTAssertTrue(sheets.buttons[title].waitForExistence(timeout: 5))
        asked()
        sheets.buttons[title].tap()
    }

    /// Ends on the Server screen, connected to nothing. The Keychain outlives the app, so an
    /// earlier run that stopped half way can leave a pairing.
    func forgetServer() {
        openServerScreen()
        for title in ["Disconnect from server", "Forget server"] where buttons[title].exists { disconnect(title) }
        XCTAssertTrue(buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    func goBack() { navigationBars.buttons.firstMatch.tap() }

    func attachScreenshot(to test: XCTestCase, named name: String) {
        let attachment = XCTAttachment(screenshot: screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        test.add(attachment)
    }
}
