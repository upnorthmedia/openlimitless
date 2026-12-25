import XCTest

/// Drives the real app against a stand-in server. The intent is the first version's pairing: the
/// app connects by code or link, remembers the server, and says so when the server ends it.
@MainActor
final class ServerUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws {
        continueAfterFailure = false
        app.launch()
        // The Keychain outlives the app, so an earlier run that stopped half way can leave a pairing.
        openServerScreen()
        if app.buttons["Disconnect"].exists { disconnect() }
        if app.buttons["Forget this server"].exists { app.buttons["Forget this server"].tap() }
        XCTAssertTrue(app.buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    func testPairsWithATypedCodeUntilTheServerRefusesIt() async throws {
        let server = try await StandInServer()
        attachScreenshot(named: "Not connected")
        type(server.address, into: "Address")
        type("wrong", into: "Code")
        app.buttons["Connect"].tap()
        XCTAssertTrue(text(containing: "didn't accept that code").waitForExistence(timeout: 5))
        attachScreenshot(named: "Code refused")

        app.textFields["Code"].tap()
        app.textFields["Code"].typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "wrong".count))
        type(StandInServer.code, into: "Code")
        app.buttons["Connect"].tap()
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 5))
        attachScreenshot(named: "Connected")

        app.terminate()
        app.launch()
        XCTAssertTrue(text(containing: "Home recorder").waitForExistence(timeout: 5))
        attachScreenshot(named: "Home connected")

        server.revoke()
        openServerScreen()
        XCTAssertTrue(text(containing: "Home recorder no longer accepts this iPhone").waitForExistence(timeout: 5))
        attachScreenshot(named: "Refused")
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(text(containing: "Disconnected").waitForExistence(timeout: 5))
    }

    func testALinkConnectsOnlyAfterAsking() async throws {
        let server = try await StandInServer()
        let address = server.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!
        app.open(URL(string: "openlimitless://pair?server=\(address)&code=\(StandInServer.code)")!)
        XCTAssertTrue(app.staticTexts[server.address].waitForExistence(timeout: 5))
        XCTAssertEqual(server.requests, [])
        attachScreenshot(named: "Link")

        app.navigationBars["Connect to server"].buttons["Cancel"].tap()
        XCTAssertTrue(app.navigationBars["Connect to server"].waitForNonExistence(timeout: 5))
        XCTAssertEqual(server.requests, [])

        app.open(URL(string: "openlimitless://pair?server=\(address)&code=\(StandInServer.code)")!)
        XCTAssertTrue(app.navigationBars["Connect to server"].waitForExistence(timeout: 5))
        app.buttons["Connect"].firstMatch.tap()
        openServerScreen()
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        disconnect()
        XCTAssertTrue(app.buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    private func openServerScreen() {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Server'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(app.navigationBars["Server"].waitForExistence(timeout: 5))
    }

    private func disconnect() {
        app.buttons["Disconnect"].tap()
        XCTAssertTrue(text(containing: "Disconnect from").waitForExistence(timeout: 5))
        attachScreenshot(named: "Disconnecting")
        app.sheets.buttons["Disconnect"].tap()
    }

    private func type(_ text: String, into field: String) {
        app.textFields[field].tap()
        app.textFields[field].typeText(text)
    }

    private func text(containing part: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
    }

    private func attachScreenshot(named name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
