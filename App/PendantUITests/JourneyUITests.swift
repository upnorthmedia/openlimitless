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

        app.show("Recordings")
        // The longest one: 15 repeats of the speech, with a pause of 4 minutes after 5 of them.
        app.staticTexts[app.length(seconds: 176)].firstMatch.tap()
        // The worker downloads its model before the first transcript.
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS 'dentist'")).firstMatch.waitForExistence(timeout: 300))
        app.attachScreenshot(to: self, named: "3 Transcript")
        let title = app.pageTitle

        // One of the lines is corrected, and the search finds the others.
        app.startCorrecting()
        try app.correct("dentist", to: "orthodontist")
        let corrected = app.buttons.matching(NSPredicate(format: "label CONTAINS 'orthodontist'")).firstMatch
        XCTAssertTrue(corrected.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label ==[c] 'Your server heard “dentist”'")).firstMatch.exists)
        app.attachScreenshot(to: self, named: "4 Corrected a line")
        app.goBack()
        // The words that this iPhone kept.
        app.staticTexts[app.length(seconds: 176)].firstMatch.tap()
        XCTAssertTrue(corrected.waitForExistence(timeout: 10))
        app.goBack()

        // Only the server searches, so this is what it kept.
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("orthodontist")
        let kept = app.buttons.matching(NSPredicate(format: "label CONTAINS 'orthodontist' AND label CONTAINS %@", "\(title), At ")).firstMatch
        // The server loads the model that compares meanings for its first search.
        XCTAssertTrue(kept.waitForExistence(timeout: 60))
        app.attachScreenshot(to: self, named: "5 Correction kept")

        field.buttons["Clear text"].tap()
        field.typeText("dentist")
        // All three recordings say it, and only the one read above has the pause. A transcript can write "Dentist".
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'dentist' AND label CONTAINS %@", "\(title), At ")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "6 Search results")
        // Any repeat is right. The server's sentences for looped speech differ from run to run,
        // and search opens at the one nearest in meaning.
        let found = result.label
        result.tap()
        let elapsed = app.staticTexts["elapsed"]
        XCTAssertTrue(elapsed.waitForExistence(timeout: 10))
        try assertClock(elapsed.label, isAtAWordSaid: 8.7)
        let opened = Double(try app.seconds(elapsed.label))
        let times = try app.clock(opened < 58.7 ? opened : opened + 240, after: title)
        XCTAssertTrue(times.contains { found.contains("At \($0)") }, "\(found) at \(elapsed.label)")

        // "test" is said 4 seconds into each repeat: after its line starts, and before the word that was searched for.
        try app.coordinate(ofWord: "test").tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        try assertClock(elapsed.label, isAtAWordSaid: 4.1)
        app.attachScreenshot(to: self, named: "7 Playing from a word")
        app.buttons["Pause"].tap()
        app.goBack()

        // The ask: a word that wasn't found doesn't hide where the other one was said, and is named.
        // On iOS 26 the menu has only a button for Search until it is pressed again.
        app.show("Search")
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.buttons["Clear text"].tap()
        field.tap()
        // The server looks for partial matches only when nothing fits by words or by meaning. The other
        // word is "and" because a mishearing can mean something like a search with a word such as "real".
        field.typeText("and Kaitlyn")
        let partial = app.buttons.matching(NSPredicate(format: "label CONTAINS '“Kaitlyn” wasn\\'t found here.'")).firstMatch
        XCTAssertTrue(partial.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'partial match'")).firstMatch.exists)
        app.attachScreenshot(to: self, named: "8 Partial match")
        partial.tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 10))
        // The smallest model puts "and" from 8.7 to 9.7 seconds into a repeat.
        try assertClock(elapsed.label, isAtAWordSaid: 9.0)
        app.goBack()

        // Delete now erases a recording everywhere. Which pages those are is typed in scripts/journey.
        let deleted = SimulatedRecording.short.length(in: app)
        app.show("Recordings")
        app.staticTexts[deleted].firstMatch.tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.sheets.buttons["Delete"].waitForExistence(timeout: 5))
        app.sheets.buttons["Delete"].tap()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[deleted].exists)
        app.show("Settings")
        let recentlyDeleted = app.buttons["Recently deleted"]
        app.bringIntoView(recentlyDeleted)
        recentlyDeleted.tap()
        let now = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Delete now '")).firstMatch
        XCTAssertTrue(now.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "9 Recently deleted")
        now.tap()
        XCTAssertTrue(app.sheets.buttons["Delete now"].waitForExistence(timeout: 5))
        app.sheets.buttons["Delete now"].tap()
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 10))
        // The pendant was cleared in the first sync, and says so in the next.
        app.goBack()
        app.syncAgain()
        app.bringIntoView(recentlyDeleted)
        recentlyDeleted.tap()
        let waiting = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Waiting for'"))
        let deadline = Date.now + 60
        while waiting.firstMatch.exists, .now < deadline { usleep(200_000) }
        XCTAssertEqual(waiting.count, 0)
        app.attachScreenshot(to: self, named: "10 Erased")

        // The pages are compared next, and none may arrive meanwhile.
        app.terminate()
    }

    /// The speech repeats every 11.74 seconds. A clock rounds down, and may have played on a little.
    private func assertClock(_ clock: String, isAtAWordSaid second: Double) throws {
        let seconds = try clock.split(separator: ":").reduce(0) { $0 * 60 + (try XCTUnwrap(Double($1))) }
        let since = (seconds + 1 - second).truncatingRemainder(dividingBy: 11.74)
        XCTAssertTrue((0..<4).contains(since), clock)
    }
}
