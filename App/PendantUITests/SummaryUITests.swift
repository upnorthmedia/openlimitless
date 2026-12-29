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
        if !app.button(with: long).waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testReadsNormallyUntilTheServerHasWrittenSomething() throws {
        let server = try StandInServer()
        let asked = try readWithoutASummary(on: server)
        app.goBack()
        XCTAssertFalse(app.button(with: title).exists)
        XCTAssertFalse(recap.exists)
        app.attachScreenshot(to: self, named: "Recordings without a model")

        write(about: asked, on: server)
        comeBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 10))
        // The owner chose who spoke and how much is left to do for each row.
        XCTAssertTrue(app.button(with: "\(title), Ben and Priya, 3 to-dos").exists)
        app.attachScreenshot(to: self, named: "Recordings with a recap")

        // It can all be read while the server is away, and leaves with it.
        server.stop()
        app.terminate()
        app.launch()
        XCTAssertTrue(recap.waitForExistence(timeout: 5))
        XCTAssertTrue(app.button(with: title).exists)
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        XCTAssertTrue(app.button(with: long).waitForExistence(timeout: 5))
        XCTAssertFalse(app.button(with: title).exists)
        XCTAssertFalse(recap.exists)
    }

    /// They would fill the list with rows that say only a time. One the server hasn't listened to yet stays.
    func testRecordingsWithoutWordsAreHiddenUntilTheyAreAskedFor() throws {
        let short = app.button(with: SimulatedRecording.short.length(in: app))
        let waiting = app.button(with: SimulatedRecording.oldest.length(in: app))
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
        for shown in [app.button(with: long), waiting] { XCTAssertTrue(shown.exists) }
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

    func testAToDoOfADayPlaysTheSecondItWasSaid() throws {
        let server = try StandInServer()
        let asked = try readWithoutASummary(on: server)
        let title = app.pageTitle
        app.goBack()
        write(about: asked, on: server)
        comeBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 10))
        let item = app.buttons["Call the dentist"]
        XCTAssertFalse(item.exists)
        unfold.tap()
        XCTAssertTrue(item.waitForExistence(timeout: 5))
        // The owner's ask: the time it was said, here 9.6 seconds into the speech after the pause.
        let last = app.buttons["Send the project notes on Friday"].valueText
        XCTAssertTrue(try app.clock(58.7 + 240 + 9.6, after: title).contains { last == "Said \($0)" }, last)
        app.attachScreenshot(to: self, named: "To-dos of a day")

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
        XCTAssertTrue(app.buttons["Summary"].waitForExistence(timeout: 15))
        // The page still shows what was played last, instead of the summary that came after it. The label leaves
        // out the part of a second that can have reached the next line.
        let middle = app.windows.firstMatch.frame.midY, said = [heard, heard + 1].map(speech(at:))
        let shown = try app.linesNow().filter { abs($0.middle - middle) < 100 }.map(\.words)
        XCTAssertTrue(shown.contains { words in said.contains(where: words.hasPrefix) }, "\(shown) at \(heard)")
        app.attachScreenshot(to: self, named: "Opened from a to-do")
        app.goBack()
        XCTAssertTrue(recap.waitForExistence(timeout: 5))
    }

    func testARecordingOpensAtItsSummaryWhoseToDosPlay() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.staticTexts[title].waitForExistence(timeout: 5))
        XCTAssertTrue(sentence("A made-up recording").exists)
        let item = app.buttons["Send the project notes on Friday"], words = app.button(with: "the project notes on Friday.")
        XCTAssertTrue(item.isHittable)
        XCTAssertFalse(words.exists)
        app.attachScreenshot(to: self, named: "Summary")

        // It is said from 9.6 seconds on, and the transcript's line about it starts at 9.8.
        let tapped = Date.now
        item.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let heard = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(heard, 9)
        XCTAssertLessThanOrEqual(Double(heard), 9.6 + Date.now.timeIntervalSince(tapped))
        app.buttons["Pause"].tap()
        app.buttons["Transcript"].tap()
        XCTAssertTrue(words.wait(for: \.isHittable, toEqual: true, timeout: 10))
        app.attachScreenshot(to: self, named: "The words of a to-do")

        // The time under it plays too. "Buy coffee" is said from 7.32 seconds on.
        app.buttons["Summary"].tap()
        let coffee = app.buttons["Buy coffee"]
        XCTAssertTrue(coffee.waitForExistence(timeout: 5))
        for _ in 1...4 where !coffee.isHittable { app.swipeDown() }
        let pressed = Date.now
        coffee.coordinate(withNormalizedOffset: CGVector(dx: 0.05, dy: 0.85)).tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        let second = try app.seconds(app.staticTexts["elapsed"].label)
        XCTAssertGreaterThanOrEqual(second, 7)
        XCTAssertLessThanOrEqual(Double(second), 7.4 + Date.now.timeIntervalSince(pressed))
    }

    /// The owner's ask: a long recording shows a short list of headings, each with the time it was, and a press
    /// opens that moment.
    func testAChapterPlaysTheMomentItStarts() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .withChapters) }
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.staticTexts["Chapters"].waitForExistence(timeout: 5))
        let chapter = app.buttons["Things to remember"]
        XCTAssertLessThan(app.buttons["Buy coffee"].frame.maxY, app.staticTexts["Chapters"].frame.minY)
        app.bringIntoView(chapter)
        // 63.38 seconds into the audio, which leaves out 4 minutes before it. Nothing else in view is from then.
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
        app.buttons["Pause"].tap()
        XCTAssertEqual(chapter.valueText, "Playing")
        app.attachScreenshot(to: self, named: "Playing a chapter")
        app.buttons["Transcript"].tap()
        XCTAssertTrue(chapter.waitForNonExistence(timeout: 5))
        let read = try app.writtenOnScreen().map(\.string.spaceless)
        XCTAssertTrue(read.contains { line in times.contains(where: line.contains) }, "\(times) in \(read)")
        app.attachScreenshot(to: self, named: "The words of a chapter")
    }

    /// DESIGN.md, A recording's page and its summary: each part begins under the two names with the same room, wherever
    /// you were in the other. At the largest text a part opened in its middle, because the page only guessed where it
    /// begins.
    func testAPartBeginsWithTheSameRoomFromAnywhereAtTheLargestText() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .withChapters) }
        app.connect(to: server)
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        let row = app.button(with: long)
        app.bringIntoView(row)
        row.tap()
        let summary = sentence("A made-up recording"), words = app.button(with: "Hello from the simulated pendant")
        let names = app.buttons["Transcript"]
        XCTAssertTrue(summary.waitForExistence(timeout: 5))
        let roomAboveSummary = summary.frame.minY - names.frame.maxY
        names.tap()
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        let roomAboveWords = words.frame.minY - names.frame.maxY

        app.buttons["Summary"].tap()
        XCTAssertTrue(summary.waitForExistence(timeout: 5))
        app.swipeUp()
        XCTAssertEqual(names.frame.minY, app.navigationBars.firstMatch.frame.maxY, accuracy: 1, "The band is still there.")
        names.tap()
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        XCTAssertEqual(words.frame.minY - names.frame.maxY, roomAboveWords, accuracy: 1)
        app.attachScreenshot(to: self, named: "The words, from further down the summary")
        app.buttons["Summary"].tap()
        XCTAssertTrue(summary.waitForExistence(timeout: 5))
        XCTAssertEqual(summary.frame.minY - names.frame.maxY, roomAboveSummary, accuracy: 1)
    }

    /// Someone can be reading when the model is done.
    func testASummaryThatArrivesLeavesTheWordsWhereTheyAre() throws {
        let server = try StandInServer()
        _ = try readWithoutASummary(on: server)
        app.goBack()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        server.hold("GET /v1/transcript")
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        let read = try app.scrollToSomeLine()
        wait(for: "the request") { server.isHolding }
        server.release()
        XCTAssertTrue(app.buttons["Summary"].waitForExistence(timeout: 15))
        XCTAssertTrue(try app.linesNow().contains { $0.words == read.words && abs($0.middle - read.middle) < 1 })
        app.attachScreenshot(to: self, named: "A summary that arrived")
        app.buttons["Summary"].tap()
        XCTAssertTrue(sentence("A made-up recording").waitForExistence(timeout: 5))
    }

    func testSaysWhenTheModelGaveUp() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .failed) }
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(sentence("Your server couldn't write a summary.").waitForExistence(timeout: 5))
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").isHittable)
        app.attachScreenshot(to: self, named: "No summary could be written")
        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()
        server.answer("GET /v1/recordings") { (_: [String: String]) in Examples.recordings(asked) }
        server.answer("GET /v1/recaps") { (_: [String: String]) in Examples.recaps(asked, [.failed]) }
        comeBack()
        XCTAssertTrue(app.recap("Your server couldn't write this day's recap.", folded: "Could not write the recap, 3 to-dos").waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "No recap could be written")

        // DESIGN.md: "What is missing stands under what there is." One is written again, and the other failed.
        server.answer("GET /v1/recaps") { (_: [String: String]) in Examples.recaps(asked, [.failed, .outOfDate]) }
        comeBack()
        let folded = app.button(with: "Could not write all of the recap, 6 to-dos"), text = recap
        XCTAssertTrue(app.recap("Your server couldn't write all of this day's recap.", folded: "Could not write all of the recap, 6 to-dos").waitForExistence(timeout: 10))
        if folded.exists { folded.tap() }
        for part in [text, sentence("Not all of the recap is ready"), sentence("Your server couldn't write all of this day's recap.")] {
            XCTAssertTrue(part.waitForExistence(timeout: 5), "\(part)")
        }
        app.attachScreenshot(to: self, named: "Half a recap")
    }

    // MARK: - Steps

    /// Ends in the long recording, whose words this iPhone then keeps.
    /// - Returns: the app's request for them, which says how a server knows the recording.
    private func readWithoutASummary(on server: StandInServer) throws -> String {
        server.answer("GET /v1/transcript", Examples.transcript)
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        for part in ["Summary", "Transcript"] { XCTAssertFalse(app.buttons[part].exists, part) }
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

    private var recap: XCUIElement { app.recap() }

    /// Shows all of a day's to-dos. Today only the newest is in the open.
    private var unfold: XCUIElement {
        app.buttons.matching(NSPredicate(format: "label IN %@", ["Show 2 more to-dos", "Recap and 3 to-dos"])).firstMatch
    }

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

    private func wait(for what: String, until condition: @escaping () -> Bool) {
        let expectation = expectation(for: NSPredicate { _, _ in condition() }, evaluatedWith: nil)
        expectation.expectationDescription = what
        wait(for: [expectation], timeout: 15)
    }
}
