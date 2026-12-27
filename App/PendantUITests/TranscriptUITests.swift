import XCTest

/// The intent is the first version's "Transcripts and search" and "Word timestamps, so you can tap a
/// word to hear it", in the states DESIGN.md names. The simulated pendant's recordings repeat the
/// speech the API's transcript example was made from, so its words are really there to hear.
@MainActor
final class TranscriptUITests: XCTestCase {
    private let app = XCUIApplication()
    /// 15 repeats of the speech, and 3.
    private let long = "2 min, 56 sec", short = "35 sec"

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

    func testReadsTapsAWordAndSearches() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)

        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:00")
        app.attachScreenshot(to: self, named: "Transcript")

        // "dentist," starts at 8.68 seconds, and its line at 4.68.
        let word = try app.coordinate(ofWord: "dentist")
        let tapped = Date.now
        word.tap()
        let heard = try app.seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThanOrEqual(Double(heard), 8.68 + Date.now.timeIntervalSince(tapped))
        app.attachScreenshot(to: self, named: "Playing from a word")

        // The mark moves on at 9.8 seconds. The next line lasts 1.4 seconds, which a slow computer can spend
        // between two looks at the screen, so the mark may already be on any line after the tapped one.
        await fulfillment(of: [expectation(for: NSPredicate(format: "isSelected == false"), evaluatedWith: line("when no real device"))], timeout: 10)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "isSelected == true")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(line("Hello from the simulated pendant").isSelected)
        app.buttons["Pause"].tap()

        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked) }
        app.goBack()
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search")
        field.tap()
        field.typeText("dentist")
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        XCTAssertTrue(result.label.contains("At 0:08"), result.label)
        app.attachScreenshot(to: self, named: "Search results")
        result.tap()
        XCTAssertTrue(line("when no real device").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:08")
        XCTAssertTrue(line("when no real device").isSelected)
        app.attachScreenshot(to: self, named: "Opened from search")

        // One server's words and results don't stay when another takes its place.
        let other = try await StandInServer(id: "s2")
        // Unlike the app's own `open`, the system's leaves the recording on the screen.
        XCUIDevice.shared.system.open(app.pairingLink(to: other))
        app.acceptPairingLink()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertFalse(line("when no real device").exists)
        // Neither does the recording close when that one stops accepting this iPhone. The transcript asks
        // again every 5 seconds. Leaving the app to hurry it can lose the tap on Back below, which then
        // lands while the app is still opening.
        other.revoke()
        XCTAssertTrue(app.staticTexts["Can't get the transcript"].waitForExistence(timeout: 15))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(result.exists)
    }

    /// ROADMAP.md, "Ask your recordings, with links to the exact moment".
    func testAnswersAQuestionAndPlaysTheMomentItCameFrom() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        let recording = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()

        let question = "What did I want to do about my teeth?"
        server.answer("GET /v1/search") { Examples.search($0, found: recording, example: "search-by-meaning", for: question) }
        server.answer("POST /v1/ask") { _ in .json("424 Failed Dependency", Examples.data("error-model-away")) }
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(question)
        let ask = app.buttons["Ask “\(question)”"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["1 recording"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search with a question")
        ask.tap()

        XCTAssertTrue(app.staticTexts["Can't answer"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["The language model is off or too busy. Check that it is running, then ask again."].exists)
        app.attachScreenshot(to: self, named: "Model is off")

        server.answer("POST /v1/ask") { _ in .json("200 OK", Examples.data("ask-nothing-found")) }
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["No answer found"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "No answer found")
        app.goBack()

        server.answer("POST /v1/ask") { .json("200 OK", Examples.answer(to: $0, from: recording)) }
        server.hold("POST /v1/ask")
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        ask.tap()
        XCTAssertTrue(app.staticTexts["Looking through your transcripts"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking")
        // The answer also comes while another screen is open.
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        server.release()
        await fulfillment(of: [expectation(for: NSPredicate { _, _ in server.asked == 3 }, evaluatedWith: nil)], timeout: 5)
        app.show("Search")
        XCTAssertTrue(app.staticTexts["You wanted to call the dentist."].waitForExistence(timeout: 5))
        let moment = app.buttons.matching(NSPredicate(format: "label CONTAINS 'At 0:08' AND label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(moment.exists)
        app.attachScreenshot(to: self, named: "Answer")

        // "call the dentist" starts at 8.28 seconds, and plays without another press.
        moment.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        let heard = try app.seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThan(heard, 30)
        app.attachScreenshot(to: self, named: "Playing from an answer")
        app.goBack()
        XCTAssertTrue(app.staticTexts["You wanted to call the dentist."].waitForExistence(timeout: 5))
        XCTAssertEqual(server.asked, 3)
    }

    func testSaysWhyThereIsNoTranscriptAndKeepsTheOnesItHas() async throws {
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Transcript not ready"].exists)
        app.attachScreenshot(to: self, named: "Recording without a server")
        app.goBack()

        let server = try await StandInServer()
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Play"].isEnabled)
        app.attachScreenshot(to: self, named: "Transcript not ready")

        // It appears without leaving the screen.
        server.answer("GET /v1/transcript", Examples.transcript)
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 10))
        app.goBack()

        server.stop()
        app.terminate()
        app.launch()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        app.goBack()
        app.staticTexts[short].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Server not reachable")
        app.goBack()

        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.searchFields.firstMatch.exists)
    }

    private var elapsed: XCUIElement { app.staticTexts["elapsed"] }

    /// The first line that starts with these words.
    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }
}

private extension StandInServer {
    /// How often it was asked a question.
    var asked: Int { requests.count { $0 == "POST /v1/ask" } }
}
