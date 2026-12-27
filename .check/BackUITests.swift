import XCTest

@MainActor
final class BackUITests: XCTestCase {
    private let app = XCUIApplication()

    func testBack() throws {
        for variant in [0, 1, 2, 3, 4, 5, 6, 0] {
            app.launchArguments = ["-NothingSaved", "-RecapVariant", "\(variant)"]
            app.launch()
            app.buttons["Try sample recordings"].tap()
            XCTAssertTrue(app.staticTexts["3 action items"].waitForExistence(timeout: 60))
            app.staticTexts["3 action items"].tap()
            let item = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Call the plumber about the kitchen sink'")).firstMatch
            guard item.waitForExistence(timeout: 20) else { print("LOOK variant \(variant): no item"); continue }
            app.attachScreenshot(to: self, named: "unfolded \(variant)")
            item.tap()
            guard app.buttons["Pause"].waitForExistence(timeout: 20) else { print("LOOK variant \(variant): did not open"); continue }
            app.attachScreenshot(to: self, named: "opened \(variant)")
            var backs = 0
            while backs < 5, !item.exists { app.goBack(); backs += 1; _ = item.waitForExistence(timeout: 4) }
            print("LOOK variant \(variant): back pressed \(backs) times")
            app.terminate()
        }
    }
}
