import XCTest

/// The intent is the plan's "the whole first version is shown working together". Drives the real app
/// and a simulated pendant against a real server, which `scripts/journey` starts. It skips without one.
@MainActor
final class JourneyUITests: XCTestCase {
    private let app = XCUIApplication()

    func testFromThePendantToAWordFoundOnTheServer() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let address = environment["JOURNEY_ADDRESS"], let code = environment["JOURNEY_CODE"] else {
            throw XCTSkip("scripts/journey runs this one")
        }
        continueAfterFailure = false
        app.launch()

        app.openServerScreen()
        app.connect(toServerAt: address, code: code)
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "1 Connected")
        app.goBack()

        app.syncPendant()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 60))
        app.attachScreenshot(to: self, named: "2 Backed up")

        // The longest one: 15 repeats of the speech.
        app.staticTexts["2 min, 56 sec"].firstMatch.tap()
        // The worker downloads its model first. While other worktrees ran servers too, this has taken 6 minutes.
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS 'dentist'")).firstMatch.waitForExistence(timeout: 900))
        app.attachScreenshot(to: self, named: "3 Transcript")
        app.goBack()

        app.searchFields["Search recordings"].tap()
        app.searchFields["Search recordings"].typeText("dentist")
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'dentist' AND label CONTAINS 'At 0:08'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "4 Search results")
        result.tap()
        let elapsed = app.staticTexts["elapsed"]
        XCTAssertTrue(elapsed.waitForExistence(timeout: 10))
        XCTAssertEqual(elapsed.label, "0:08")

        // "test" is said 4 seconds in: after its line starts, and before the word that was searched for.
        try app.coordinate(ofWord: "test").tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        XCTAssertTrue(["0:04", "0:05", "0:06"].contains(elapsed.label), elapsed.label)
        app.attachScreenshot(to: self, named: "5 Playing from a word")

        // The pages are compared next, and none may arrive meanwhile.
        app.terminate()
    }
}
