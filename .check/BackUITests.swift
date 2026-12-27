import XCTest

@MainActor
final class BackUITests: XCTestCase {
    private let app = XCUIApplication()

    func testBack() throws {
        for variant in [7, 8, 0] {
            app.launchArguments = ["-NothingSaved", "-RecapVariant", "\(variant)"]
            app.launch()
            app.buttons["Try sample recordings"].tap()
            let fold = app.descendants(matching: .any)["3 action items"].firstMatch
            guard fold.waitForExistence(timeout: 60) else { print("LOOK variant \(variant): no recap"); continue }
            fold.tap()
            let item = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Call the plumber about the kitchen sink'")).firstMatch
            guard item.waitForExistence(timeout: 20) else { print("LOOK variant \(variant): no item"); continue }
            app.attachScreenshot(to: self, named: "unfolded \(variant)")
            item.tap()
            guard app.buttons["Pause"].waitForExistence(timeout: 20) else { print("LOOK variant \(variant): did not open"); continue }
            app.attachScreenshot(to: self, named: "opened \(variant)")
            var backs = 0
            let player = app.staticTexts["elapsed"]
            while backs < 5, player.exists { app.goBack(); backs += 1; _ = player.waitForNonExistence(timeout: 4) }
            print("LOOK variant \(variant): back pressed \(backs) times")
            app.buttons["Select recordings"].tap()
            _ = app.staticTexts["Select recordings"].waitForExistence(timeout: 5)
            app.attachScreenshot(to: self, named: "selecting \(variant)")
            if item.exists { item.tap() }
            print("LOOK variant \(variant): while selecting, item there \(item.exists), opens \(player.waitForExistence(timeout: 5))")
            app.terminate()
        }
    }
}
