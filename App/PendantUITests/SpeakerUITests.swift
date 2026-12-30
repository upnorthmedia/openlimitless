import XCTest

/// The intent is the brief of speakers on the iPhone, in DESIGN.md's Speakers. The stand-in server says that
/// two people share the simulated pendant's speech.
@MainActor
final class SpeakerUITests: UITestCase {
    private let app = XCUIApplication()
    private var long: String { app.length(seconds: 176) }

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

    /// "A name stands above the first line of each turn, 'Speaker 1' until named, and a line with no speaker
    /// does not look like the previous speaker's. Pressing the name opens 'Who is this?' with a name field and
    /// the people already known."
    func testNamesASpeakerByTypingAndByChoosing() throws {
        let server = try StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        XCTAssertEqual(try firstNames(4), ["Speaker 1", "Speaker 2", "Speaker 1", "Unknown speaker"])
        app.attachScreenshot(to: self, named: "Speakers")
        let question = app.navigationBars["Who is this?"]
        // DESIGN.md: "Targets are at least 44 by 44 pt." The name itself is lower than that.
        for edge in [-20.0, 22] {
            app.turn(of: "Speaker 2").coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: 20, dy: edge)).tap()
            XCTAssertTrue(question.waitForExistence(timeout: 5), "\(edge)")
            app.buttons["Cancel"].tap()
            XCTAssertTrue(question.waitForNonExistence(timeout: 5))
        }

        app.pressName(of: app.turn(of: "Speaker 1"))
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        // Nobody has a name yet, so there is nothing to do but type.
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Save name"].isEnabled)
        type("Emma")
        app.attachScreenshot(to: self, named: "Who is this")
        app.buttons["Save name"].tap()
        XCTAssertTrue(app.turn(of: "Emma").waitForExistence(timeout: 5))
        XCTAssertEqual(try firstNames(4), ["Emma", "Speaker 2", "Emma", "Unknown speaker"])

        // One person can come out as two speakers.
        app.pressName(of: app.turn(of: "Speaker 2"))
        XCTAssertTrue(app.staticTexts["People you named"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Who is this, with people")
        app.buttons["Emma"].firstMatch.tap()
        XCTAssertTrue(question.waitForNonExistence(timeout: 5))
        XCTAssertEqual(try firstNames(4), ["Emma", "Emma", "Emma", "Unknown speaker"])
        XCTAssertEqual(people.known.names, ["Emma"])
    }

    /// "For a named speaker it offers changing the name everywhere, saying someone else spoke here, or removing
    /// the person after a confirmation."
    func testChangesCorrectsAndRemovesAName() throws {
        let server = try StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        nameBoth()

        app.pressName(of: app.turn(of: "Emma"))
        XCTAssertTrue(app.navigationBars["Emma"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "A named speaker")
        app.buttons["Change name"].tap()
        XCTAssertTrue(app.navigationBars["Change name"].waitForExistence(timeout: 5))
        replaceName("Emma", with: "adam")
        let taken = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Someone else is already called adam.'")).firstMatch
        XCTAssertTrue(taken.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Name is taken")
        replaceName("adam", with: "Emma B.")
        XCTAssertTrue(app.turn(of: "Emma B.").waitForExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Emma B."])

        app.pressName(of: app.turn(of: "Adam"))
        app.buttons["Someone else spoke here"].tap()
        XCTAssertTrue(app.navigationBars["Who is this?"].waitForExistence(timeout: 5))
        app.buttons["Everything Adam says in this recording"].tap()
        app.textFields["Name"].tap()
        type("Carl")
        app.buttons["Save name"].tap()
        XCTAssertTrue(app.turn(of: "Carl").waitForExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Carl", "Emma B."])

        app.pressName(of: app.turn(of: "Carl"))
        app.buttons["Remove Carl"].tap()
        XCTAssertTrue(app.alerts["Remove Carl?"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Remove somebody")
        app.alerts.buttons["Keep Carl"].tap()
        XCTAssertTrue(app.alerts.firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertEqual(people.known.names, ["Adam", "Carl", "Emma B."])
        app.buttons["Remove Carl"].tap()
        app.alerts.buttons["Remove Carl"].tap()
        XCTAssertTrue(app.turn(of: "Speaker 2").waitForExistence(timeout: 5))
        XCTAssertEqual(try firstNames(2), ["Emma B.", "Speaker 2"])
        XCTAssertEqual(people.known.names, ["Adam", "Emma B."])
    }

    /// The task: "The owner can take a speaker's name off, or correct it on, only the lines someone else said".
    func testTakesANameOffOneLineAndGivesItAnother() throws {
        let server = try StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        nameBoth()
        XCTAssertEqual(try firstNames(4), ["Emma", "Adam", "Emma", "Unknown speaker"])

        // Emma's turn has two lines, and the second is somebody else's.
        app.pressName(of: app.turn(of: "Emma"))
        app.buttons["Someone else spoke here"].tap()
        let all = app.buttons["Lines, All 2"]
        XCTAssertTrue(all.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Someone else spoke here")
        all.tap()
        // iOS has a second one without words inside each.
        let lines = app.switches.matching(NSPredicate(format: "label != ''"))
        XCTAssertTrue(lines.element(boundBy: 1).waitForExistence(timeout: 5))
        XCTAssertEqual(lines.count, 2)
        lines.element(boundBy: 0).tap()
        XCTAssertEqual(lines.element(boundBy: 0).value as? String, "0")
        app.attachScreenshot(to: self, named: "Which lines")
        lines.element(boundBy: 1).tap()
        app.goBack()
        // With no line left there is nothing to say it of.
        XCTAssertTrue(app.staticTexts["Check at least one line first."].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Leave without a name"].isEnabled)
        app.attachScreenshot(to: self, named: "No line left")
        app.buttons["Lines, 0 of 2"].tap()
        lines.element(boundBy: 1).tap()
        app.goBack()
        XCTAssertTrue(app.buttons["Lines, 1 of 2"].waitForExistence(timeout: 5))
        app.buttons["Leave without a name"].tap()
        let question = app.navigationBars["Who is this?"]
        XCTAssertTrue(question.waitForNonExistence(timeout: 5))
        XCTAssertEqual(try firstNames(4), ["Emma", "Unknown speaker", "Adam", "Emma"])
        app.attachScreenshot(to: self, named: "One line without a name")

        app.pressName(of: app.turn(of: "Unknown speaker"))
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Who said this line")
        app.buttons["Adam"].firstMatch.tap()
        XCTAssertTrue(question.waitForNonExistence(timeout: 5))
        // One turn now, with the line after it.
        XCTAssertEqual(try firstNames(4), ["Emma", "Adam", "Emma", "Unknown speaker"])
        XCTAssertEqual(people.known.names, ["Adam", "Emma"])
    }

    /// "The same sheet also lets the owner mark one named person as themselves and take that back."
    func testMarksOnePersonAsYourselfAndTakesItBack() throws {
        let server = try StandInServer()
        let people = StandInPeople(on: server)
        open(on: server)
        nameBoth()

        let mark = app.switches["This is me"]
        app.pressName(of: app.turn(of: "Emma"))
        XCTAssertTrue(mark.waitForExistence(timeout: 5))
        XCTAssertEqual(mark.value as? String, "0")
        mark.tap()
        wait(for: "the mark") { people.known.me == "Emma" }
        app.attachScreenshot(to: self, named: "This is me")
        XCTAssertEqual(mark.value as? String, "1")
        app.buttons["Close"].tap()

        app.pressName(of: app.turn(of: "Adam"))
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
    func testNamesThatArriveLeaveTheWordsWhereTheyAre() throws {
        let server = try StandInServer()
        server.answer("GET /v1/transcript") { Examples.conversation(for: $0, names: nil) }
        open(on: server)
        XCTAssertFalse(app.turn(of: "Speaker 1").exists)
        XCTAssertFalse(app.turn(of: "Unknown speaker").exists)
        app.attachScreenshot(to: self, named: "No speaker known yet")
        app.goBack()

        server.answer("GET /v1/transcript") { Examples.conversation(for: $0, names: [:]) }
        server.hold("GET /v1/transcript")
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
        // The names come between the lines, so only the first one on the page can stay to the point.
        _ = try app.scrollToSomeLine()
        let read = try firstLine()
        wait(for: "the request") { server.isHolding }
        server.release()
        XCTAssertTrue(app.turn(of: "Speaker 1").waitForExistence(timeout: 5))
        let after = try firstLine()
        XCTAssertTrue(after.words.hasSuffix(read.words), "\(after.words) after \(read.words)")
        XCTAssertEqual(after.top, read.top, accuracy: 1)
        app.attachScreenshot(to: self, named: "Names have arrived")
    }

    // MARK: - Steps

    /// Ends in the long recording.
    private func open(on server: StandInServer) {
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(app.button(with: "Hello from the simulated pendant").waitForExistence(timeout: 5))
    }

    private func nameBoth() {
        for (speaker, given) in [("Speaker 1", "Emma"), ("Speaker 2", "Adam")] {
            app.pressName(of: app.turn(of: speaker))
            let field = app.textFields["Name"]
            XCTAssertTrue(field.waitForExistence(timeout: 5))
            // Only while there are names to choose from does the field wait for a press.
            if given == "Adam" { field.tap() }
            type(given)
            app.buttons["Save name"].tap()
            XCTAssertTrue(app.turn(of: given).waitForExistence(timeout: 5))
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

    /// Who speaks, from the top of the page.
    private func firstNames(_ count: Int) throws -> [String] {
        let known = ["Speaker 1", "Speaker 2", "Unknown speaker", "Emma", "Emma B.", "Adam", "Carl"]
        let lines = try app.linesNow().sorted { $0.top < $1.top }
        return lines.compactMap { line in known.first { line.words.hasPrefix("\($0), ") } }.prefix(count).map(\.self)
    }

    /// The first line whose words start on the page.
    private func firstLine() throws -> XCUIApplication.Line {
        let top = app.navigationBars.firstMatch.frame.maxY
        return try XCTUnwrap(try app.linesNow().filter { $0.top > top }.min { $0.top < $1.top })
    }

    private func wait(for what: String, until condition: @escaping () -> Bool) {
        let expectation = expectation(for: NSPredicate { _, _ in condition() }, evaluatedWith: nil)
        expectation.expectationDescription = what
        wait(for: [expectation], timeout: 15)
    }
}
