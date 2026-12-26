import XCTest

/// Pictures for the pull request, not part of it.
@MainActor
final class PicturesUITests: XCTestCase {
    private let app = XCUIApplication()

    private func take(_ name: String, _ image: XCUIScreenshot) {
        let attachment = XCTAttachment(screenshot: image)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func testPictures() async throws {
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.buttons["Try sample recordings"].tap()
        XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 30))
        app.staticTexts["19 sec"].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 20))
        XCUIDevice.shared.orientation = .landscapeLeft
        try await Task.sleep(for: .seconds(4))
        take("on its side, app", app.screenshot())
        take("on its side, window", app.windows.firstMatch.screenshot())
        take("on its side, screen", XCUIScreen.main.screenshot())
        XCUIDevice.shared.orientation = .portrait
        try await Task.sleep(for: .seconds(2))
        app.goBack()
        XCTAssertTrue(app.buttons["Select recordings"].waitForExistence(timeout: 20))
        app.buttons["Select recordings"].tap()
        try await Task.sleep(for: .seconds(2))
        take("select pressed", XCUIScreen.main.screenshot())
    }
}
