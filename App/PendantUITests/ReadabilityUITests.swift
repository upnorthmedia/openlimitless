import XCTest

/// The intent is DESIGN.md's rules that at the largest text no word breaks, and that a raw error
/// message is never shown on its own.
@MainActor
final class ReadabilityUITests: XCTestCase {
    private let app = XCUIApplication()
    private let largestText = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]

    override func setUp() async throws { continueAfterFailure = false }

    func testRecordingsThatCantBeOpenedSayWhatToDo() {
        app.launchArguments = ["-StorageBroken"]
        app.launch()
        let row = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Could not save recordings,'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Recordings can't be opened")
        XCTAssertTrue(row.label.contains("open it again"), row.label)
        // SQLite's own words for this.
        XCTAssertFalse(row.label.contains("unable to open"), row.label)
    }

    func testThePendantCardBreaksNoWordAtTheLargestText() {
        app.launchArguments = largestText
        app.launch()
        app.syncPendant()
        app.swipeDown()
        let title = app.staticTexts["Connected"]
        let battery = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Battery '")).firstMatch
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Largest text, pendant card")
        // One line of this size is about 65 points, two are about 130.
        XCTAssertLessThan(title.frame.height, 90)
        XCTAssertLessThan(battery.frame.height, 90)
        XCTAssertGreaterThanOrEqual(battery.frame.minY, title.frame.maxY)
    }
}
