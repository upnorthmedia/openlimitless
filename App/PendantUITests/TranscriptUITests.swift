import XCTest

/// The intent is the first version's "Transcripts and search" and "Word timestamps, so you can tap a
/// word to hear it", in the states DESIGN.md names. The simulated pendant's recordings repeat the
/// speech the API's transcript example was made from, so its words are really there to hear.
@MainActor
final class TranscriptUITests: UITestCase {
    private let app = XCUIApplication()
    /// 15 repeats of the speech, and 3.
    private var long: String { app.length(seconds: 176) }
    private var short: String { app.length(seconds: 35) }

    override func start() {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.button(with: long).waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testReadsTapsAWordAndSearches() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)

        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:00")
        let title = app.pageTitle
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
        wait(for: [expectation(for: NSPredicate(format: "value != 'Playing'"), evaluatedWith: app.button(with: "when no real device"))], timeout: 10)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "value == 'Playing'")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertNotEqual(app.button(with: "Hello from the simulated pendant").value as? String, "Playing")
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
        let result = app.button(with: "call the dentist")
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        XCTAssertTrue(try says(result, 8.68, after: title), result.label)
        app.attachScreenshot(to: self, named: "Search results")
        result.tap()
        XCTAssertTrue(app.button(with: "when no real device").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:08")
        XCTAssertEqual(app.button(with: "when no real device").value as? String, "Playing")
        app.attachScreenshot(to: self, named: "Opened from search")

        // One server's words and results don't stay when another takes its place.
        let other = try StandInServer(id: "s2")
        // Unlike the app's own `open`, the system's leaves the recording on the screen.
        XCUIDevice.shared.system.open(app.pairingLink(to: other))
        app.acceptPairingLink()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.button(with: "when no real device").exists)
        // Neither does the recording close when that one stops accepting this iPhone. The transcript asks
        // again every 5 seconds. Leaving the app to hurry it can lose the tap on Back below, which then
        // lands while the app is still opening.
        other.revoke()
        XCTAssertTrue(app.staticTexts["Can't get the transcript"].waitForExistence(timeout: 15))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(result.exists)
    }

    /// The owner's ask: a transcript shows the actual time, "6:15pm instead of 3:15:24". The player says how
    /// far into the audio it is, and the audio leaves out the pause of 4 minutes.
    func testShowsWhenWordsWereSaidAfterAPause() throws {
        // What was synced before stays as old as it is. From an empty folder, this recording began an hour ago.
        app.terminate()
        app.launchArguments = ["-SavedIn", UUID().uuidString]
        app.launch()
        app.syncPendant()
        app.show("Recordings")
        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        let title = app.pageTitle
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked, afterThePause: true) }
        app.goBack()
        // Only today has its hours, and shortly after midnight an hour ago is yesterday.
        if Calendar.current.isDateInToday(.now - 3900) {
            let hours = app.descendants(matching: .any).matching(NSPredicate(format: "label MATCHES '[0-9]+ recordings?, between .+ and .+'")).firstMatch
            XCTAssertTrue(hours.waitForExistence(timeout: 5))
            let end = hours.label.spaceless
            let times = try app.clock(176.1 + 240, after: title).map(\.spaceless)
            XCTAssertTrue(times.contains { end.hasSuffix("and\($0)") }, "\(times) in \(end)")
        }
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("dentist")
        let result = app.button(with: "call the dentist")
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        // 5 times 11.74 seconds, the pause, and 8.68 seconds.
        XCTAssertTrue(try says(result, 58.7 + 240 + 8.68, after: title), result.label)
        app.attachScreenshot(to: self, named: "Search result after a pause")
        result.tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "1:07")
        XCTAssertTrue(app.button(with: "when no real device").waitForExistence(timeout: 5))
        let written = try app.writtenOnScreen().map(\.string.spaceless)
        for seconds in [4.68, 58.7 + 240 + 4.68] {
            let times = try app.clock(seconds, after: title).map(\.spaceless)
            XCTAssertTrue(written.contains { line in times.contains(where: line.contains) }, "\(times) in \(written)")
        }
        app.attachScreenshot(to: self, named: "Transcript across a pause")

        // One can go on past midnight, and then its words are from another day than its start.
        let midnight = Calendar.current.startOfDay(for: .now - 3 * 86_400)
        server.answer("GET /v1/search") { Examples.search($0, for: "dentist", saidAt: midnight + 600, inOneFrom: midnight - 600) }
        app.goBack()
        // On iOS 26 the menu has only a button for Search until it is pressed again.
        app.show("Search")
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.buttons["Clear text"].tap()
        field.tap()
        field.typeText("dentist")
        let after = app.descendants(matching: .any).matching(NSPredicate(format: "label ENDSWITH %@", "This recording isn't on this iPhone.")).firstMatch
        XCTAssertTrue(after.waitForExistence(timeout: 10))
        for part in [midnight.formatted(.dateTime.month(.abbreviated).day()), "At \(app.clock(midnight + 600))"] {
            XCTAssertTrue(after.label.contains(part), "\(part) in \(after.label)")
        }
        app.attachScreenshot(to: self, named: "Said after midnight")
    }

    /// ROADMAP.md, "Ask your recordings, with links to the exact moment".
    func testAnswersAQuestionAndPlaysTheMomentItCameFrom() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        let title = app.pageTitle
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
        let ask = app.button(with: "Ask it as a question, “\(question)”")
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Found in 1 recording"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search with a question")
        ask.tap()

        XCTAssertTrue(app.staticTexts["Can't answer"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["The language model is off or too busy. Check that it is running, then ask again."].exists)
        app.attachScreenshot(to: self, named: "Model is off")

        server.answer("POST /v1/ask") { _ in .json("200 OK", Examples.data("ask-nothing-found")) }
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["No answer found"].waitForExistence(timeout: 5))
        // DESIGN.md, Ask: "It's there without an answer too, because then it can be the reason."
        let notice = app.staticTexts["You haven't marked a speaker as yourself, so I searched everyone's lines."]
        XCTAssertTrue(notice.exists)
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
        XCTAssertTrue(app.button(with: long).waitForExistence(timeout: 5))
        server.release()
        wait(for: [expectation(for: NSPredicate { _, _ in server.asked == 3 }, evaluatedWith: nil)], timeout: 5)
        app.show("Search")
        XCTAssertTrue(app.staticTexts["You wanted to call the dentist."].waitForExistence(timeout: 5))
        let moment = app.button(with: "call the dentist")
        XCTAssertTrue(moment.exists)
        XCTAssertTrue(try says(moment, 8.28, after: title), moment.label)
        XCTAssertTrue(notice.exists)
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

    func testSaysWhyThereIsNoTranscriptAndKeepsTheOnesItHas() throws {
        app.button(with: long).tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Transcript not ready"].exists)
        app.attachScreenshot(to: self, named: "Recording without a server")
        app.goBack()

        let server = try StandInServer()
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Play"].isEnabled)
        app.attachScreenshot(to: self, named: "Transcript not ready")

        // It appears without leaving the screen.
        server.answer("GET /v1/transcript", Examples.transcript)
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 10))
        app.goBack()

        server.stop()
        app.terminate()
        app.launch()
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        app.goBack()
        app.button(with: short).tap()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Server not reachable")
        app.goBack()

        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        XCTAssertTrue(app.button(with: long).waitForExistence(timeout: 5))
        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.searchFields.firstMatch.exists)
    }

    /// The intent is that a person can ask for a recording's transcript again, that the old one stays
    /// until the new one is ready, and that without a server the menu says what is missing.
    func testTranscribesAgainAndKeepsTheOldWordsMeanwhile() throws {
        app.button(with: long).tap()
        openMenu()
        XCTAssertFalse(transcribeAgain.isEnabled)
        XCTAssertTrue(transcribeAgain.label.contains("Connect to your server first"), transcribeAgain.label)
        app.attachScreenshot(to: self, named: "Transcribe again without a server")
        closeMenu()
        app.goBack()

        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("POST /v1/recordings/\(Examples.recordingID)/transcript") { (_: Request) in
            // From here on, as the server does it.
            server.answer("GET /v1/transcript") { Examples.transcript(for: $0, again: "queued") }
            return .json("202 Accepted", Examples.transcript(for: Examples.query(of: asked), again: "queued")!)
        }
        openMenu()
        app.attachScreenshot(to: self, named: "Transcribe again")
        transcribeAgain.tap()
        let question = app.alerts["Transcribe again?"]
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        XCTAssertTrue(question.staticTexts.element(boundBy: 1).label.contains("faster-whisper"))
        app.attachScreenshot(to: self, named: "Asking to transcribe again")
        question.buttons["Transcribe again"].tap()

        XCTAssertTrue(note("Your server is making a new transcript").waitForExistence(timeout: 5))
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").exists)
        app.attachScreenshot(to: self, named: "Transcribing again")
        openMenu()
        XCTAssertFalse(transcribeAgain.isEnabled)
        closeMenu()

        // The new one takes its place without leaving the screen.
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, hearing: "Greetings", insteadOf: "Hello") }
        XCTAssertTrue(app.button(with: "Greetings from the simulated pendant").waitForExistence(timeout: 10))
        XCTAssertFalse(app.button(with: "Hello from the simulated pendant").exists)
        XCTAssertFalse(note("Your server is making a new transcript").exists)
        app.goBack()

        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, again: "failed") }
        app.button(with: long).tap()
        XCTAssertTrue(note("Your server couldn't make a new transcript").waitForExistence(timeout: 5))
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").exists)
        app.attachScreenshot(to: self, named: "No new transcript")
    }

    /// DESIGN.md: "Could not transcribe" has a button now that the server can try again.
    func testTriesAgainWhenARecordingCouldNotBeTranscribed() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.withoutWords("failed", for: $0) }
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.staticTexts["Could not transcribe"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Could not transcribe")

        // The server doesn't have it any more.
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.alerts["Can't transcribe this again"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Can't transcribe this again")
        app.alerts.buttons["Close"].tap()

        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("POST /v1/recordings/\(Examples.wordlessID)/transcript") { (_: Request) in
            server.answer("GET /v1/transcript") { Examples.withoutWords("queued", for: $0) }
            return .json("202 Accepted", Examples.withoutWords("queued", for: Examples.query(of: asked))!)
        }
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        server.answer("GET /v1/transcript", Examples.transcript)
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 10))
    }

    private var transcribeAgain: XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Transcribe again'")).firstMatch
    }

    private func openMenu() {
        XCTAssertTrue(app.buttons["More"].waitForExistence(timeout: 5))
        app.buttons["More"].tap()
        XCTAssertTrue(transcribeAgain.waitForExistence(timeout: 5))
    }

    private func closeMenu() {
        // Beside the back button. Further down, the tap could reach a word and play it.
        app.navigationBars.firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.5)).tap()
        XCTAssertTrue(transcribeAgain.waitForNonExistence(timeout: 5))
    }

    private func note(_ start: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }

    private var elapsed: XCUIElement { app.staticTexts["elapsed"] }

    /// Whether a search result or a moment has the time of what was said some seconds after the title's.
    private func says(_ element: XCUIElement, _ seconds: Double, after title: String) throws -> Bool {
        try app.clock(seconds, after: title).contains { element.label.contains("At \($0)") }
    }
}

private extension StandInServer {
    /// How often it was asked a question.
    var asked: Int { requests.count { $0 == "POST /v1/ask" } }
}
