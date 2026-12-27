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
        _ = element.waitForExistence(timeout: 20)
        // A row behind the bar at the bottom counts as hittable, and pressing it presses the bar.
        for _ in 0..<12 where !(element.exists && element.isHittable && element.frame.maxY < app.frame.maxY - 120) { app.swipeUp(velocity: .slow) }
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
        XCTAssertTrue(app.buttons["Leave samples"].waitForExistence(timeout: 20))
        app.attachScreenshot(to: self, named: "5 samples, syncing")
        // The largest text puts all but the newest below the first screen.
        XCTAssertTrue(app.staticTexts["Three reminders"].waitForExistence(timeout: 20))
        try await take("6 samples")
        reach(app.staticTexts["3 action items"])
        app.staticTexts["3 action items"].tap()
        try await take("6b samples, action items of the day")
        let item = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Call the plumber about the kitchen sink'")).firstMatch
        reach(item)
        item.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 20))
        try await take("6c opened from a line of the recap")
        app.buttons["Pause"].tap()
        app.goBack()
        try await take("6d back from it")
        for _ in 0..<12 where !(app.staticTexts["3 action items"].exists && app.staticTexts["3 action items"].isHittable) { app.swipeDown(velocity: .slow) }
        app.staticTexts["3 action items"].tap()
        reach(app.staticTexts["19 sec"])
        app.staticTexts["19 sec"].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 20))
        try await Task.sleep(for: .seconds(1))
        app.buttons["Play"].tap()
        try await take("7 sample transcript, playing")
        app.buttons["Pause"].tap()
        app.swipeUp(velocity: .slow)
        try await take("7b sample transcript, further down")
        let speaker = app.buttons["Speaker 1"].firstMatch
        reach(speaker)
        speaker.tap()
        try await take("7c who is this")
        app.textFields["Name"].tap()
        app.typeText("Emma")
        app.buttons["Save name"].tap()
        XCTAssertTrue(app.buttons["Emma"].firstMatch.waitForExistence(timeout: 20))
        try await take("7d a named speaker")
        app.goBack()
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 20))
        field.tap()
        field.typeText("dentist")
        try await take("8 sample search")
        app.typeText("\n")
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 20))
        try await take("9 sample opened from search")
        XCUIDevice.shared.orientation = .landscapeLeft
        try await take("9b sample on its side")
        XCUIDevice.shared.orientation = .portrait
        app.goBack()
        if !field.waitForExistence(timeout: 2) { app.show("Search") }
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "dentist".count) + "When can I pick up the car?")
        try await take("9c sample question")
        let ask = app.buttons["Ask “When can I pick up the car?”"]
        reach(ask)
        ask.tap()
        try await take("9d sample answer")
        app.swipeUp(velocity: .slow)
        try await take("9e sample answer, further down")
        app.goBack()
        app.show("Recordings")
        // The list is where it was left, further down.
        for _ in 0..<12 where !(app.buttons["Select recordings"].exists && app.buttons["Select recordings"].isHittable) { app.swipeDown() }
        app.buttons["Select recordings"].tap()
        reach(app.staticTexts["19 sec"])
        app.staticTexts["19 sec"].tap()
        try await take("9f selecting samples")
        app.buttons["Share"].tap()
        XCTAssertTrue(app.shareSheet.waitForExistence(timeout: 20))
        try await take("9g sharing a sample")
        app.closeShareSheet()
        app.buttons["Cancel"].tap()
        app.show("Settings")
        try await take("10 sample settings")
        app.swipeUp(velocity: .slow)
        try await take("11 sample settings, further down")
    }
}
