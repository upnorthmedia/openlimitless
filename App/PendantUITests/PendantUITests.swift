import XCTest

/// Drives the real app against the simulated pendant.
@MainActor
final class PendantUITests: XCTestCase {
    override func setUp() async throws {
        continueAfterFailure = false
    }

    func testConnectSyncAndPlay() {
        let app = XCUIApplication()
        app.launch()
        app.buttons["Connect pendant"].tap()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        attachScreenshot(of: app, named: "Synced")

        // The newest demo recording is 15 repeats of 11.74 seconds.
        app.staticTexts["2 min, 56 sec"].firstMatch.tap()
        let elapsed = app.staticTexts["elapsed"]
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:00")
        app.buttons["Play"].tap()
        let moved = expectation(for: NSPredicate(format: "label == '0:02'"), evaluatedWith: elapsed)
        wait(for: [moved], timeout: 10)
        XCTAssertTrue(app.buttons["Pause"].exists)
        attachScreenshot(of: app, named: "Playing")

        // Saved recordings must still be there without a pendant.
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["2 min, 56 sec"].firstMatch.waitForExistence(timeout: 5))
    }

    private func attachScreenshot(of app: XCUIApplication, named name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
