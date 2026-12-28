import XCTest

/// The intent is the plan's "Titles, summaries and action items" and "Daily recap" on the iPhone, where
/// DESIGN.md puts them. The simulated pendant's recordings repeat the speech the API's examples were made
/// from, so what the action items are about is really said there.
@MainActor
final class SummaryUITests: UITestCase {
    private let app = XCUIApplication()
    private var long: String { app.length(seconds: 176) }
    private let title = "Test recording and three reminders"

    override func start() {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testReadsNormallyUntilTheServerHasWrittenSomething() throws {
        let server = try StandInServer()
        let asked = try readWithoutASummary(on: server)
        app.goBack()
        XCTAssertFalse(app.staticTexts[title].exists)
        XCTAssertFalse(recap.exists)
        app.attachScreenshot(to: self, named: "Recordings without a model")

        write(about: asked, on: server)
        comeBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts[title].firstMatch.exists)
        app.attachScreenshot(to: self, named: "Recordings with a recap")

        // It can all be read while the server is away, and leaves with it.
        server.stop()
        app.terminate()
        app.launch()
        XCTAssertTrue(recap.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts[title].firstMatch.exists)
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[title].exists)
        XCTAssertFalse(recap.exists)
    }

    /// They would fill the list with rows that say only a time. One the server hasn't listened to yet stays.
    func testRecordingsWithoutWordsAreHiddenUntilTheyAreAskedFor() throws {
        let short = app.staticTexts[SimulatedRecording.short.length(in: app)].firstMatch
        let waiting = app.staticTexts[SimulatedRecording.oldest.length(in: app)].firstMatch
        let row = app.switches["Show recordings without words"]
        let server = try StandInServer()
        let asked = try readWithoutASummary(on: server)
        app.goBack()
        XCTAssertTrue(short.waitForExistence(timeout: 5))
        XCTAssertFalse(row.exists)
        app.attachScreenshot(to: self, named: "Before the server says which have no words")

        let wordless = SimulatedRecording.short.pages
        server.answer("GET /v1/recordings") { (_: [String: String]) in Examples.recordings(asked, wordless: wordless) }
        server.answer("GET /v1/recaps") { (_: [String: String]) in Examples.noRecaps() }
        comeBack()
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertEqual(row.value as? String, "0")
        XCTAssertFalse(short.exists)
        for shown in [app.staticTexts[long].firstMatch, waiting] { XCTAssertTrue(shown.exists) }
        app.attachScreenshot(to: self, named: "Recordings without words are hidden")

        row.switches.firstMatch.tap()
        XCTAssertTrue(short.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Recordings without words are shown")
        app.terminate()
        app.launch()
        XCTAssertTrue(short.waitForExistence(timeout: 5))
        XCTAssertEqual(row.value as? String, "1")

        // Nobody shares or deletes a recording that they can't see.
        app.buttons["Select recordings"].tap()
        short.tap()
        XCTAssertTrue(app.staticTexts["1 selected"].waitForExistence(timeout: 5))
        row.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["0 selected"].waitForExistence(timeout: 5))
        XCTAssertFalse(short.exists)
        app.attachScreenshot(to: self, named: "Selecting with recordings without words hidden")
        app.buttons["Cancel"].tap()
    }

    func testAnActionItemOfADayPlaysTheSecondItWasSaid() throws {
        let server = try StandInServer()
        let asked = try readWithoutASummary(on: server)
        let title = app.pageTitle
        app.goBack()
        write(about: asked, on: server)
        comeBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 10))
        let item = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Call the dentist'")).firstMatch
        XCTAssertFalse(item.exists)
        app.staticTexts["3 action items"].tap()
        XCTAssertTrue(item.waitForExistence(timeout: 5))
        // The owner's ask: the time it was said, here 9.6 seconds into the speech after the pause.
        let last = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Send the project notes on Friday'")).firstMatch
        XCTAssertTrue(try app.clock(58.7 + 240 + 9.6, after: title).contains { last.label.hasPrefix($0) }, last.label)
        app.attachScreenshot(to: self, named: "Action items of a day")

        // The words this iPhone kept come first, and what was written about them after.
        server.hold("GET /v1/transcript")
        // "call the dentist" starts at 8.28 seconds, and plays without another press. On a slow Mac the press
        // returns seconds after the app has begun to play, so the time counts from before it.
        let pressed = Date.now
        item.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThanOrEqual(Double(heard), 8.28 + Date.now.timeIntervalSince(pressed))
        wait(for: "the request") { server.isHolding }
        server.release()
        wait(for: "the summary") { self.app.staticTexts[self.title].exists || self.line("Call the dentist").exists }
        // What was played last is still where the page puts it, between the title and the player, instead of a
        // summary further down. The label leaves out the part of a second that can have reached the next line.
        let middle = app.windows.firstMatch.frame.midY, said = [heard, heard + 1].map(speech(at:))
        let shown = try app.linesNow().filter { abs($0.middle - middle) < 100 }.map(\.words)
        XCTAssertTrue(shown.contains { words in said.contains(where: words.hasPrefix) }, "\(shown) at \(heard)")
        app.attachScreenshot(to: self, named: "Opened from an action item")
        app.goBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 5))
    }

    func testASummaryStandsAboveTheTranscriptAndPlays() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts[title].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'A made-up recording'")).firstMatch.exists)
        let item = line("Send the project notes on Friday")
        XCTAssertTrue(item.isHittable)
        app.attachScreenshot(to: self, named: "Summary")

        // It is said from 9.6 seconds on, and the transcript's line about it starts at 9.8.
        let tapped = Date.now
        item.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 9)
        XCTAssertLessThanOrEqual(Double(heard), 9.6 + Date.now.timeIntervalSince(tapped))
        wait(for: [expectation(for: NSPredicate(format: "isHittable == true"), evaluatedWith: line("the project notes"))], timeout: 10)
        app.attachScreenshot(to: self, named: "Playing an action item")

        // Its time plays too. "Buy coffee" is said from 7.32 seconds on.
        app.buttons["Pause"].tap()
        let coffee = line("Buy coffee")
        for _ in 1...4 where !coffee.isHittable { app.swipeDown() }
        let pressed = Date.now
        coffee.coordinate(withNormalizedOffset: CGVector(dx: 0.05, dy: 0.5)).tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let second = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(second, 7)
        XCTAssertLessThanOrEqual(Double(second), 7.4 + Date.now.timeIntervalSince(pressed))
    }

    /// The owner's ask: a long recording shows a short list of headings above its transcript, each with the
    /// time it was, and a press opens that moment.
    func testAChapterPlaysTheMomentItStarts() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .withChapters) }
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Chapters"].waitForExistence(timeout: 5))
        let chapter = line("Things to remember")
        XCTAssertLessThan(line("The last reminders").frame.maxY, app.staticTexts["Action items"].frame.minY)
        // 63.38 seconds into the audio, which leaves out 4 minutes before it. No line in view is from then.
        let written = try app.writtenOnScreen().map(\.string.spaceless)
        let times = try app.clock(63.38 + 240, after: app.pageTitle).map(\.spaceless)
        XCTAssertTrue(written.contains { line in times.contains(where: line.contains) }, "\(times) in \(written)")
        app.attachScreenshot(to: self, named: "Chapters")

        let tapped = Date.now
        chapter.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 63)
        XCTAssertLessThanOrEqual(Double(heard), 63.38 + Date.now.timeIntervalSince(tapped))
        // The list has made way for the line that is heard, so only the transcript can say when that was.
        wait(for: [expectation(for: NSPredicate(format: "isHittable == false"), evaluatedWith: app.staticTexts["Chapters"])], timeout: 10)
        let read = try app.writtenOnScreen().map(\.string.spaceless)
        XCTAssertTrue(read.contains { line in times.contains(where: line.contains) }, "\(times) in \(read)")
        app.attachScreenshot(to: self, named: "Playing a chapter")
    }

    /// Someone can be reading when the model is done.
    func testASummaryThatArrivesLeavesTheWordsWhereTheyAre() throws {
        let server = try StandInServer()
        _ = try readWithoutASummary(on: server)
        app.goBack()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        server.hold("GET /v1/transcript")
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        let read = try app.scrollToSomeLine()
        wait(for: "the request") { server.isHolding }
        let answered = server.requests.count
        server.release()
        wait(for: "the answer") { server.requests.count > answered }
        // The summary is above the screen, where it may not be drawn, so nothing says when it is there.
        _ = app.staticTexts[title].waitForExistence(timeout: 3)
        XCTAssertTrue(try app.linesNow().contains { $0.words == read.words && abs($0.middle - read.middle) < 1 })
        for _ in 1...4 where !app.staticTexts[title].isHittable { app.swipeDown() }
        XCTAssertTrue(app.staticTexts[title].isHittable)
    }

    func testSaysWhenTheModelGaveUp() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .failed) }
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(sentence("Your server couldn't write a summary.").waitForExistence(timeout: 5))
        XCTAssertTrue(line("Hello from the simulated pendant").isHittable)
        app.attachScreenshot(to: self, named: "No summary could be written")
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()
        server.answer("GET /v1/recordings") { (_: [String: String]) in Examples.recordings(asked) }
        server.answer("GET /v1/recaps") { (_: [String: String]) in Examples.recaps(asked, isWritten: false) }
        comeBack()
        XCTAssertTrue(sentence("Your server couldn't write this day's recap.").waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "No recap could be written")
    }

    // MARK: - Steps

    /// Ends in the long recording, whose words this iPhone then keeps.
    /// - Returns: the app's request for them, which says how a server knows the recording.
    private func readWithoutASummary(on server: StandInServer) throws -> String {
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        for heading in ["Action items", "Transcript"] { XCTAssertFalse(app.staticTexts[heading].exists, heading) }
        app.attachScreenshot(to: self, named: "Recording without a summary")
        return try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
    }

    private func write(about asked: String, on server: StandInServer) {
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        server.answer("GET /v1/recordings") { (_: [String: String]) in Examples.recordings(asked) }
        server.answer("GET /v1/recaps") { (_: [String: String]) in Examples.recaps(asked) }
    }

    /// The app asks for everything again when it comes to the front.
    private func comeBack() {
        XCUIDevice.shared.press(.home)
        app.activate()
    }

    private var recap: XCUIElement { sentence("You made one short test recording") }

    private func sentence(_ start: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }

    /// How the line starts that is said then. The speech is 11.74 seconds long and is said again and again.
    private func speech(at second: Int) -> String {
        switch Double(second).truncatingRemainder(dividingBy: 11.74) {
        case ..<4.68: "Hello from the simulated pendant"
        case ..<9.8: "when no real device"
        default: "the project notes"
        }
    }

    /// The first line that starts with these words.
    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }

    private func wait(for what: String, until condition: @escaping () -> Bool) {
        let expectation = expectation(for: NSPredicate { _, _ in condition() }, evaluatedWith: nil)
        expectation.expectationDescription = what
        wait(for: [expectation], timeout: 15)
    }
}
