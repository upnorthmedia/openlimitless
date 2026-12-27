import XCTest

/// The intent is the brief of speakers on the iPhone, in DESIGN.md's Speakers. The stand-in server says that
/// two people share the simulated pendant's speech.
@MainActor
final class SpeakerUITests: XCTestCase {
    private let app = XCUIApplication()
    private var long: String { app.length(seconds: 176) }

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

    /// "A name stands above the first line of each turn, 'Speaker 1' until named, and a line with no speaker
    /// does not look like the previous speaker's. Pressing the name opens 'Who is this?' with a name field and
    /// the people already known."
    func testNamesASpeakerByTypingAndByChoosing() async throws {
        let server = try await StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        XCTAssertEqual(try firstNames(4), ["Speaker 1", "Speaker 2", "Speaker 1", "Unknown speaker"])
        XCTAssertFalse(app.buttons["Unknown speaker"].exists)
        // DESIGN.md: "Targets are at least 44 by 44 pt."
        XCTAssertGreaterThanOrEqual(name("Speaker 1").frame.height, 44)
        app.attachScreenshot(to: self, named: "Speakers")

        name("Speaker 1").tap()
        XCTAssertTrue(app.navigationBars["Who is this?"].waitForExistence(timeout: 5))
        // Nobody has a name yet, so there is nothing to do but type.
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Save name"].isEnabled)
        type("Emma")
        app.attachScreenshot(to: self, named: "Who is this")
        app.buttons["Save name"].tap()
        XCTAssertTrue(name("Emma").waitForExistence(timeout: 5))
        XCTAssertEqual(try firstNames(4), ["Emma", "Speaker 2", "Emma", "Unknown speaker"])

        // One person can come out as two speakers.
        name("Speaker 2").tap()
        XCTAssertTrue(app.staticTexts["People you named"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Who is this, with people")
        app.buttons["Emma"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Who is this?"].waitForNonExistence(timeout: 5))
        XCTAssertEqual(try firstNames(4), ["Emma", "Emma", "Emma", "Unknown speaker"])
        XCTAssertEqual(people.known.names, ["Emma"])
    }

    /// "For a named speaker it offers changing the name everywhere, saying someone else spoke here, or removing
    /// the person after a confirmation."
    func testChangesCorrectsAndRemovesAName() async throws {
        let server = try await StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        nameBoth()

        name("Emma").tap()
        XCTAssertTrue(app.navigationBars["Emma"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "A named speaker")
        app.buttons["Change name"].tap()
        XCTAssertTrue(app.navigationBars["Change name"].waitForExistence(timeout: 5))
        replaceName("Emma", with: "adam")
        let taken = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Someone else is already called adam.'")).firstMatch
        XCTAssertTrue(taken.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Name is taken")
        replaceName("adam", with: "Emma B.")
        XCTAssertTrue(name("Emma B.").waitForExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Emma B."])

        name("Adam").tap()
        app.buttons["Someone else spoke here"].tap()
        XCTAssertTrue(app.navigationBars["Who is this?"].waitForExistence(timeout: 5))
        app.textFields["Name"].tap()
        type("Carl")
        app.buttons["Save name"].tap()
        XCTAssertTrue(name("Carl").waitForExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Carl", "Emma B."])

        name("Carl").tap()
        app.buttons["Remove Carl"].tap()
        XCTAssertTrue(app.alerts["Remove Carl?"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Remove somebody")
        app.alerts.buttons["Keep Carl"].tap()
        XCTAssertTrue(app.alerts.firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Carl", "Emma B."])
        app.buttons["Remove Carl"].tap()
        app.alerts.buttons["Remove Carl"].tap()
        XCTAssertTrue(name("Speaker 2").waitForExistence(timeout: 5))
        XCTAssertEqual(try firstNames(2), ["Emma B.", "Speaker 2"])
        XCTAssertEqual(people.known.names, ["Adam", "Emma B."])
    }

    /// "The same sheet also lets the owner mark one named person as themselves and take that back."
    func testMarksOnePersonAsYourselfAndTakesItBack() async throws {
        let server = try await StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        nameBoth()

        let mark = app.switches["This is me"]
        name("Emma").tap()
        XCTAssertTrue(mark.waitForExistence(timeout: 5))
        XCTAssertEqual(mark.value as? String, "0")
        mark.tap()
        wait(for: "the mark") { people.known.me == "Emma" }
        XCTAssertEqual(mark.value as? String, "1")
        app.buttons["Close"].tap()

        name("Adam").tap()
        let other = app.staticTexts["You're marked as Emma now."]
        XCTAssertTrue(other.waitForExistence(timeout: 5))
        XCTAssertEqual(mark.value as? String, "0")
        app.attachScreenshot(to: self, named: "Somebody else is you")
        mark.tap()
        wait(for: "the other mark") { people.known.me == "Adam" }
        XCTAssertFalse(other.exists)
        XCTAssertTrue(mark.wait(for: \.isEnabled, toEqual: true, timeout: 5))
        mark.tap()
        wait(for: "no mark") { people.known.me == nil }
        XCTAssertEqual(mark.value as? String, "0")

        // DESIGN.md: "An error that blocks one thing sits where that thing would be."
        XCTAssertTrue(mark.wait(for: \.isEnabled, toEqual: true, timeout: 5))
        server.stop()
        mark.tap()
        let problem = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Your server didn't answer.")).firstMatch
        XCTAssertTrue(problem.waitForExistence(timeout: 20))
        XCTAssertEqual(mark.value as? String, "0")
    }

    /// DESIGN.md, Speakers: "Names that arrive while you read don't move the words you're reading."
    func testNamesThatArriveLeaveTheWordsWhereTheyAre() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript") { Examples.conversation(for: $0, names: nil) }
        open(on: server)
        XCTAssertFalse(name("Speaker 1").exists)
        XCTAssertFalse(app.staticTexts["Unknown speaker"].exists)
        app.attachScreenshot(to: self, named: "No speaker known yet")
        app.goBack()

        server.answer("GET /v1/transcript") { Examples.conversation(for: $0, names: [:]) }
        server.hold("GET /v1/transcript")
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        // The names come between the lines, so only the first one on the page can stay to the point.
        _ = try app.scrollToSomeLine()
        let read = try firstLine()
        wait(for: "the request") { server.isHolding }
        server.release()
        XCTAssertTrue(name("Speaker 1").waitForExistence(timeout: 5))
        let after = try firstLine()
        XCTAssertEqual(after.words, read.words)
        XCTAssertEqual(after.middle, read.middle, accuracy: 1)
        app.attachScreenshot(to: self, named: "Names have arrived")
    }

    // MARK: - Steps

    /// Ends in the long recording.
    private func open(on server: StandInServer) {
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
    }

    private func nameBoth() {
        for (speaker, given) in [("Speaker 1", "Emma"), ("Speaker 2", "Adam")] {
            name(speaker).tap()
            let field = app.textFields["Name"]
            XCTAssertTrue(field.waitForExistence(timeout: 5))
            // Only while there are names to choose from does the field wait for a press.
            if given == "Adam" { field.tap() }
            type(given)
            app.buttons["Save name"].tap()
            XCTAssertTrue(name(given).waitForExistence(timeout: 5))
            XCTAssertTrue(field.waitForNonExistence(timeout: 5))
        }
    }

    private func replaceName(_ old: String, with new: String) {
        type(new, over: old)
        app.buttons["Save name"].tap()
    }

    /// Types where the keyboard is already writing, because a press on such a field opens the edit menu.
    ///
    /// The app stands still at the first key after it opened, until iOS has started its keyboard service. That
    /// took 7 seconds once on GitHub's Mac, and iOS loses keys that come meanwhile. So that key goes alone.
    private func type(_ name: String, over old: String = "") {
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        let keys = String(repeating: XCUIKeyboardKey.delete.rawValue, count: old.count) + name
        app.textFields["Name"].typeText(String(keys.prefix(1)))
        waitForField(toSay: old.isEmpty ? String(name.prefix(1)) : String(old.dropLast()))
        app.textFields["Name"].typeText(String(keys.dropFirst()))
        waitForField(toSay: name)
    }

    private func waitForField(toSay text: String) {
        let field = app.textFields.matching(NSPredicate(format: "value == %@", text)).firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5), "The field says \(app.textFields["Name"].value ?? "nothing")")
    }

    /// The first of these names above a line.
    private func name(_ name: String) -> XCUIElement { app.scrollViews.buttons[name].firstMatch }

    /// Who speaks, from the top of the page.
    private func firstNames(_ count: Int) throws -> [String] {
        let known = ["Speaker 1", "Speaker 2", "Unknown speaker", "Emma", "Emma B.", "Adam", "Carl"]
        func names(in element: any XCUIElementSnapshot) -> [(String, CGFloat)] {
            // A button also holds its label's text.
            known.contains(element.label) ? [(element.label, element.frame.minY)] : element.children.flatMap(names)
        }
        return names(in: try app.snapshot()).sorted { $0.1 < $1.1 }.prefix(count).map(\.0)
    }

    /// The first line whose words start on the page.
    private func firstLine() throws -> XCUIApplication.Line {
        let top = app.navigationBars.firstMatch.frame.maxY
        let lines = try app.linesNow().filter { !$0.words.hasPrefix("Speaker") && $0.middle > top + 40 }
        return try XCTUnwrap(lines.min { $0.middle < $1.middle })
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
