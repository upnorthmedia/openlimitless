import XCTest

/// Pictures for the pull request, not part of it.
@MainActor
final class PicturesUITests: XCTestCase {
    private let app = XCUIApplication()

    private func take(_ name: String) async throws {
        try await Task.sleep(for: .seconds(1))
        app.attachScreenshot(to: self, named: name)
    }

    private func reach(_ element: XCUIElement) {
        _ = element.waitForExistence(timeout: 5)
        for _ in 0..<12 where !(element.exists && element.isHittable) { app.swipeUp(velocity: .slow) }
    }

    func testPictures() async throws {
        app.launchArguments = ["-NothingSaved"]
        if ProcessInfo.processInfo.environment["LARGEST"] != nil {
            app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        }
        app.launch()
        try await Task.sleep(for: .seconds(2))
        try await take("1 recordings, empty")
        app.swipeUp(velocity: .slow)
        try await take("2 recordings, empty, further down")
        app.show("Settings")
        try await take("3 settings")
        app.swipeUp(velocity: .slow)
        try await take("4 settings, further down")
        guard ProcessInfo.processInfo.environment["WHICH"] == "after" else { return }
        app.show("Recordings")
        reach(app.buttons["Try sample recordings"])
        app.buttons["Try sample recordings"].tap()
        XCTAssertTrue(app.buttons["Leave samples"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "5 samples, syncing")
        XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 20))
        try await take("6 samples")
        reach(app.staticTexts["19 sec"])
        app.staticTexts["19 sec"].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        try await Task.sleep(for: .seconds(1))
        app.buttons["Play"].tap()
        try await take("7 sample transcript, playing")
        app.goBack()
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("dentist")
        try await take("8 sample search")
        app.typeText("\n")
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        try await take("9 sample opened from search")
        XCUIDevice.shared.orientation = .landscapeLeft
        try await take("9b sample on its side")
        XCUIDevice.shared.orientation = .portrait
        app.goBack()
        app.show("Settings")
        try await take("10 sample settings")
        app.swipeUp(velocity: .slow)
        try await take("11 sample settings, further down")
    }
}
