import XCTest

/// Somebody corrects one line or every line with the same wrong word, reads what was heard, undoes it, still plays
/// from a word, and never loses a correction unsaid. The simulated pendant really says "simulated" where the stand-in
/// heard "stimulated".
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

    func testShowsWhatAnotherDeviceSavedBeforeItIsReplaced() async throws {
        let server = try await StandInServer(), kept = StandInCorrections(on: server)
        try open(on: server)
        app.buttons["Correct words"].tap()
        try app.coordinate(ofWord: "stimulated").tap()
        XCTAssertTrue(app.buttons["Save words"].waitForExistence(timeout: 5))
        kept.correctElsewhere(at: 0, to: "Hello from another device")
        app.typeText("simulated")

        // What is typed while the server saves would go with the sheet.
        server.hold("PUT /v1/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4/lines")
        app.buttons["Save words"].tap()
        await fulfillment(of: [expectation(for: NSPredicate { _, _ in server.isHolding }, evaluatedWith: nil)], timeout: 5)
        app.typeText(" twice")
        XCTAssertFalse(app.buttons["Cancel"].isEnabled)
        server.release()

        let now = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'It now says “Hello from another device”'")).firstMatch
        XCTAssertTrue(now.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Changed on another device")
        app.buttons["Save words"].tap()
        XCTAssertTrue(app.buttons["Save words"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.buttons[simulated].waitForExistence(timeout: 5))
    }

    func testAnOpenSearchLooksAgainAfterACorrection() async throws {
        let server = try await StandInServer(), kept = StandInCorrections(on: server)
        try open(on: server)
        let opened = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: opened, for: kept.isUnchanged ? "dentist" : "doctor") }
        app.goBack()
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("dentist")
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        result.tap()
        let wrong = line("when no real device")
        XCTAssertTrue(wrong.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Found word, marked")
        app.buttons["Correct words"].tap()
        try app.coordinate(ofWord: "dentist", in: wrong).tap()
        app.type("doctor", saving: "Save words")
        app.attachScreenshot(to: self, named: "Corrected word, not marked any more")
        app.goBack()
        XCTAssertTrue(app.staticTexts["No results for “dentist”"].waitForExistence(timeout: 5))
    }

    // MARK: - Steps

    private let simulated = "Hello from the simulated pendant, this is a made up recording, used to test the app"

    /// - Returns: the server, which stops when nothing holds it.
    private func openTranscript(lost: (heard: String, corrected: String)? = nil) async throws -> StandInServer {
        let server = try await StandInServer()
        _ = StandInCorrections(on: server, lost: lost)
        try open(on: server)
        return server
    }

    private func open(on server: StandInServer) throws {
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the stimulated pendant").waitForExistence(timeout: 5))
    }

    private var lost: XCUIElement { app.buttons["“product” was corrected to “budget”"] }

    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }
}
