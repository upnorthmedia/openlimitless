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
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        app.attachScreenshot(to: self, named: "Settings")
        app.show("Recordings")
        app.attachScreenshot(to: self, named: "Recordings")

        // The newest demo recording is 15 repeats of 11.74 seconds.
        app.staticTexts["2 min, 56 sec"].firstMatch.tap()
        let elapsed = app.staticTexts["elapsed"]
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:00")
        app.buttons["Play"].tap()
        // Any time from there on, because XCTest can take longer than a second between two looks.
        let moved = expectation(for: NSPredicate(format: "label MATCHES '0:(0[2-9]|[1-5][0-9])'"), evaluatedWith: elapsed)
        wait(for: [moved], timeout: 10)
        XCTAssertTrue(app.buttons["Pause"].exists)
        app.attachScreenshot(to: self, named: "Playing")

        // Saved recordings must still be there without a pendant.
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["2 min, 56 sec"].firstMatch.waitForExistence(timeout: 5))
    }

    /// The Sync history screen is how someone sees what ran while the app was in the
    /// background: each sync is listed with what started it, and the list is kept on disk.
    func testSyncHistoryListsEachSync() {
        let app = XCUIApplication()
        // The simulated pendant goes on recording, so syncs start from its own updates.
        app.launchArguments = ["-PendantKeepsRecording"]
        app.launch()
        app.show("Settings")
        app.buttons["Connect pendant"].tap()
        // The first sync copies everything, so it lasts long enough to look at. The later ones take a moment.
        XCTAssertTrue(app.descendants(matching: .any)["Copying recordings"].firstMatch.waitForExistence(timeout: 20))
        let history = app.buttons["Sync history"], syncing = history.frame
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        app.attachScreenshot(to: self, named: "Settings")
        // A sync that starts or ends by itself doesn't move the row away from a finger on its way to it.
        XCTAssertTrue(history.frame.contains(CGPoint(x: syncing.midX, y: syncing.midY)), "\(syncing) became \(history.frame)")

        history.tap()
        XCTAssertTrue(app.navigationBars["Sync history"].waitForExistence(timeout: 5))
        let syncs = app.descendants(matching: .any).matching(identifier: "sync")
        XCTAssertTrue(syncs.matching(label("Pendant connected")).firstMatch.waitForExistence(timeout: 5))
        // The newest sync is listed first.
        let updated = expectation(for: label("Pendant update"), evaluatedWith: syncs.firstMatch)
        wait(for: [updated], timeout: 30)
        app.attachScreenshot(to: self, named: "Sync history")

        app.terminate()
        app.launchArguments = []
        app.launch()
        app.show("Settings")
        app.buttons["Sync history"].tap()
        XCTAssertTrue(syncs.firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(syncs.firstMatch.label.contains("Pendant update"))
    }

    private func label(_ words: String) -> NSPredicate {
        NSPredicate(format: "label CONTAINS %@", words)
    }
}
