import XCTest

/// Drives the real app against a stand-in server. The intent is the first version's pairing: the
/// app connects by code or link, remembers the server, and says so when the server ends it.
@MainActor
final class ServerUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws {
        continueAfterFailure = false
        app.launch()
        app.forgetServer()
    }

    func testPairsWithATypedCodeUntilTheServerRefusesIt() async throws {
        let server = try await StandInServer()
        app.attachScreenshot(to: self, named: "Not connected")
        type(server.address, into: "Address")
        type("wrong", into: "Code")
        app.buttons["Connect to server"].tap()
        XCTAssertTrue(text(containing: "didn't accept that code").waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Code refused")

        app.textFields["Code"].tap()
        app.textFields["Code"].typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "wrong".count))
        type(StandInServer.code, into: "Code")
        app.buttons["Connect to server"].tap()
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Connected")

        app.terminate()
        app.launch()
        app.show("Settings")
        XCTAssertTrue(text(containing: "Home recorder").waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Settings, connected")

        server.revoke()
        app.openServerScreen()
        XCTAssertTrue(text(containing: "Home recorder no longer accepts this iPhone").waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Refused")
        app.goBack()
        XCTAssertTrue(text(containing: "Needs a new code").waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Home refused")
    }

    func testALinkConnectsOnlyAfterAsking() async throws {
        let server = try await StandInServer()
        let address = server.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!
        app.open(URL(string: "openlimitless://pair?server=\(address)&code=\(StandInServer.code)")!)
        XCTAssertTrue(app.staticTexts[server.address].waitForExistence(timeout: 5))
        XCTAssertEqual(server.requests, [])
        app.attachScreenshot(to: self, named: "Link")

        app.navigationBars["Pairing link"].buttons["Cancel"].tap()
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForNonExistence(timeout: 5))
        XCTAssertEqual(server.requests, [])

        app.open(URL(string: "openlimitless://pair?server=\(address)&code=\(StandInServer.code)")!)
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 5))
        app.buttons["Connect to server"].firstMatch.tap()
        app.openServerScreen()
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.disconnect("Disconnect from server") { app.attachScreenshot(to: self, named: "Disconnecting") }
        XCTAssertTrue(app.buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    private func type(_ text: String, into field: String) {
        app.textFields[field].tap()
        app.textFields[field].typeText(text)
    }

    private func text(containing part: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
    }
}
