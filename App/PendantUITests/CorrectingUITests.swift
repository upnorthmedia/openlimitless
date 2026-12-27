import XCTest

/// The intent is the owner's yes to "Correct a wrong transcript line or title and keep it": fix one line or
/// every line with the same wrong word, read what was heard, undo it, still play from a word, and never lose
/// a correction unsaid. The simulated pendant really says "simulated" where the stand-in heard "stimulated".
@MainActor
final class CorrectingUITests: XCTestCase {
    private let app = XCUIApplication()
    private let long = "2 min, 56 sec"
    private let written = "Test recording and three reminders"

    override func setUp() async throws {
        continueAfterFailure = false
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testCorrectsAWordInEveryLineAndTakesItBack() async throws {
        let server = try await openTranscript()
        app.buttons["Correct words"].tap()
        XCTAssertFalse(app.buttons["Share"].exists)
        app.attachScreenshot(to: self, named: "Correcting words")

        try app.correct("stimulated", to: "simulated")
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Your server heard “stimulated”"].exists)
        XCTAssertTrue(app.staticTexts["“stimulated” is in 14 more lines"].exists)
        app.attachScreenshot(to: self, named: "Corrected one line")

        app.buttons["Correct 14 lines"].tap()
        XCTAssertTrue(app.staticTexts["Corrected 14 more lines"].waitForExistence(timeout: 5))
        app.buttons["Undo the other lines"].tap()
        XCTAssertTrue(app.buttons["Correct 14 lines"].waitForExistence(timeout: 5))
        app.buttons["Undo “\(simulated)”"].tap()
        XCTAssertTrue(line("Hello from the stimulated pendant").waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Your server heard “stimulated”"].exists)

        // The server keeps it, so it is there when the recording is opened again.
        try app.correct("stimulated", to: "simulated")
        app.buttons["Correct 14 lines"].tap()
        XCTAssertTrue(app.staticTexts["Corrected 14 more lines"].waitForExistence(timeout: 5))
        app.goBack()
        app.staticTexts[long].firstMatch.tap()
        let corrected = line("Hello from the simulated pendant")
        XCTAssertTrue(corrected.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Your server heard “stimulated”"].exists)
        XCTAssertTrue(app.buttons["Share"].exists)

        // In the corrected line "test" is still said 4.06 seconds into the audio. The summary above has the word too.
        let word = try app.coordinate(ofWord: "test", in: corrected), pressed = Date.now
        word.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 3)
        XCTAssertLessThanOrEqual(Double(heard), 4.06 + Date.now.timeIntervalSince(pressed))
        app.attachScreenshot(to: self, named: "Playing from a word in a corrected line")
        withExtendedLifetime(server) {}
    }

    func testATitleIsCorrectedInTheListToo() async throws {
        let server = try await openTranscript()
        app.buttons["Correct words"].tap()
        app.buttons[written].tap()
        app.type("Three reminders", saving: "Save title")
        XCTAssertTrue(app.buttons["Three reminders"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Your server wrote “\(written)”"].exists)
        app.attachScreenshot(to: self, named: "Corrected title")
        app.buttons["Done"].tap()
        XCTAssertFalse(app.staticTexts["Your server wrote “\(written)”"].exists)
        app.goBack()
        XCTAssertTrue(app.staticTexts["Three reminders"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[written].exists)

        app.staticTexts[long].firstMatch.tap()
        app.buttons["Correct words"].tap()
        app.buttons["Undo the title"].tap()
        XCTAssertTrue(app.buttons[written].waitForExistence(timeout: 5))
        app.goBack()
        XCTAssertTrue(app.staticTexts[written].waitForExistence(timeout: 5))
        withExtendedLifetime(server) {}
    }

    func testListsACorrectionThatNoLongerFits() async throws {
        let server = try await openTranscript(lost: (heard: "product", corrected: "budget"))
        XCTAssertFalse(lost.exists)
        app.buttons["1 correction no longer fits"].tap()
        XCTAssertTrue(lost.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "A correction that no longer fits")
        let pressed = Date.now
        lost.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 9)
        XCTAssertLessThanOrEqual(Double(heard), 9.94 + Date.now.timeIntervalSince(pressed))

        let remove = app.buttons["Remove “budget”"]
        for _ in 1...4 where !remove.isHittable { app.swipeDown() }
        remove.tap()
        XCTAssertTrue(app.buttons["1 correction no longer fits"].waitForNonExistence(timeout: 5))
        withExtendedLifetime(server) {}
    }

    func testKeepsWhatWasTypedWhileTheServerIsAway() async throws {
        let server = try await openTranscript()
        app.buttons["Correct words"].tap()
        try app.coordinate(ofWord: "stimulated").tap()
        XCTAssertTrue(app.buttons["Save words"].waitForExistence(timeout: 5))
        server.stop()
        app.typeText("simulated")
        app.buttons["Save words"].tap()
        let problem = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'iPhone can reach its network'")).firstMatch
        XCTAssertTrue(problem.waitForExistence(timeout: 20))
        app.attachScreenshot(to: self, named: "Server away while correcting")
        // Nor does a swipe lose it.
        app.navigationBars["Correct words"].swipeDown()
        XCTAssertTrue(app.buttons["Save words"].isHittable)

        try await server.listen()
        app.buttons["Save words"].tap()
        XCTAssertTrue(app.buttons["Save words"].waitForNonExistence(timeout: 20))
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
    }

    // MARK: - Steps

    private let simulated = "Hello from the simulated pendant, this is a made up recording, used to test the app"

    /// - Returns: the server, which stops when nothing holds it.
    private func openTranscript(lost: (heard: String, corrected: String)? = nil) async throws -> StandInServer {
        let server = try await StandInServer()
        _ = StandInCorrections(on: server, lost: lost)
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the stimulated pendant").waitForExistence(timeout: 5))
        return server
    }

    private var lost: XCUIElement { app.buttons["“product” was corrected to “budget”"] }

    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }
}
