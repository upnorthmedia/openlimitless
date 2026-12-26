import XCTest

/// Finds out when the line that says samples can't be reached. Not part of the pull request.
@MainActor
final class PicturesUITests: XCTestCase {
    private let app = XCUIApplication()

    private func note(_ text: String) { print("LOOK \(text)") }

    private func look(_ place: String) {
        let start = Date.now
        var pictured = false
        for turn in 0..<8 {
            let title = app.staticTexts["Sample recordings"], leave = app.buttons["Leave samples"]
            let at = Date.now.timeIntervalSince(start)
            let there = (title.exists, title.exists && title.isHittable, leave.exists, leave.exists && leave.isHittable)
            let good = there == (true, true, true, true)
            if !good || turn == 0 { note("\(place) turn \(turn) after \(String(format: "%.2f", at))s title \(there.0) \(there.1) leave \(there.2) \(there.3)") }
            if !good && !pictured {
                pictured = true
                app.attachScreenshot(to: self, named: "\(place) line not reached")
                let tree = XCTAttachment(string: app.debugDescription)
                tree.name = "\(place) tree"; tree.lifetime = .keepAlways; add(tree)
                note("\(place) frames title \(title.exists ? title.frame : .zero) leave \(leave.exists ? leave.frame : .zero) keyboards \(app.keyboards.count)")
            }
        }
    }

    func testPictures() async throws {
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.buttons["Try sample recordings"].tap()
        XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 60))
        let field = app.searchFields["Search recordings"]
        for round in 1...6 {
            app.show("Search")
            if !field.waitForExistence(timeout: 5) { app.show("Search") }
            field.tap()
            if round == 1 { field.typeText("dentist") }
            let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
            XCTAssertTrue(result.waitForExistence(timeout: 60))
            result.tap()
            XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Remember to buy coffee'")).firstMatch.waitForExistence(timeout: 60))
            look("round \(round)")
            app.goBack()
            look("round \(round) back")
        }
    }
}
