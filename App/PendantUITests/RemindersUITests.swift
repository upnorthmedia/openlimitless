import XCTest

/// The intent is the approved idea "Send an action item to Apple Reminders": one tap offers it, its words can
/// be changed first, nothing is added without the owner's tap, and the link in the reminder opens the
/// recording at the second the item was said.
@MainActor
final class RemindersUITests: UITestCase {
    private let app = XCUIApplication()
    private let reminders = XCUIApplication(bundleIdentifier: "com.apple.reminders")

    /// Uses Apple's own app, because only that shows what it makes of the words and the link.
    func testAnActionItemBecomesAReminderThatLeadsBack() throws {
        reminders.launch()
        // Its first start in a simulator shows a welcome, and the button on it only some seconds later.
        if reminders.staticTexts["Welcome to Reminders"].waitForExistence(timeout: 3) {
            XCTAssertTrue(reminders.buttons["Continue"].waitForExistence(timeout: 30))
            reminders.buttons["Continue"].tap()
        }
        // As on an iPhone where nobody has read yet where the words go.
        app.launchArguments = ["-KnowsWhereRemindersGo", "NO"]
        let server = try StandInServer()
        let title = try openLongRecording(on: server)

        try offer()
        let question = app.alerts["Add this to Reminders?"]
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        XCTAssertTrue(question.staticTexts.matching(NSPredicate(format: "label CONTAINS 'go to Apple'")).firstMatch.exists)
        app.attachScreenshot(to: self, named: "Said once")
        question.buttons["Cancel"].tap()
        XCTAssertFalse(choice.waitForExistence(timeout: 2))
        try offer()
        question.buttons["Continue"].tap()
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        // Its pictures come in after it.
        sleep(2)
        app.attachScreenshot(to: self, named: "Share sheet")
        let form = app.navigationBars["Reminders"]
        choice.tap()
        XCTAssertTrue(form.waitForExistence(timeout: 10))
        form.buttons["Cancel"].tap()
        // Reminders can ask before discarding the draft. While it asks, XCTest already sees the
        // share sheet behind it and no longer sees the form's navigation bar.
        let discard = app.buttons["Discard Changes"]
        if discard.waitForExistence(timeout: 5) {
            discard.tap()
            XCTAssertTrue(discard.waitForNonExistence(timeout: 5))
        }
        XCTAssertTrue(form.waitForNonExistence(timeout: 5))
        XCTAssertTrue(choice.waitForExistence(timeout: 5))

        // It isn't said a second time, also after the app was closed.
        app.terminate()
        app.launchArguments = []
        app.launch()
        app.button(with: long).tap()
        XCTAssertTrue(toDo.waitForExistence(timeout: 5))
        try offer()
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        XCTAssertFalse(question.exists)
        choice.tap()
        // After relaunch, Reminders can show a blank form for over 20 seconds on a busy simulator.
        // Wait for the field we need, not just the buttons that appear before it.
        let words = app.textFields["Title"].firstMatch
        XCTAssertTrue(words.waitForExistence(timeout: 45))
        XCTAssertTrue(form.exists)
        XCTAssertTrue(try XCTUnwrap(words.value as? String).hasPrefix("Call the dentist"))
        // Reminders puts the cursor right behind the link, where what is typed may not break it. The words
        // are some that no earlier run has left in this simulator.
        words.tap()
        app.typeText("Ask \(Int.random(in: 1000...9999))")
        // On a busy Mac its cursor jumps while it makes the words part of the link, and "Ask 6989" becomes
        // "As6k 989". So what to look for later is what its form holds now.
        let own = try XCTUnwrap((words.value as? String)?.components(separatedBy: "/").last)
        XCTAssertFalse(own.isEmpty)
        app.attachScreenshot(to: self, named: "Words changed in Reminders")
        form.buttons["Done"].tap()
        XCTAssertTrue(form.waitForNonExistence(timeout: 10))

        reminders.activate()
        // Asks for iCloud, now that there is something to sync.
        if reminders.alerts.buttons["Not Now"].waitForExistence(timeout: 10) { reminders.alerts.buttons["Not Now"].tap() }
        let made = reminders.cells.matching(NSPredicate(format: "label CONTAINS %@", "/\(own), ")).firstMatch
        XCTAssertTrue(made.waitForExistence(timeout: 10))
        XCTAssertTrue(made.label.contains("Call the dentist"), made.label)
        // Closing the form added nothing: what it held began the same and had no words of its own.
        let others = reminders.cells.matching(NSPredicate(format: "label BEGINSWITH 'Call the dentist' AND label CONTAINS '/, '"))
        XCTAssertFalse(others.firstMatch.exists)
        let picture = XCTAttachment(screenshot: reminders.screenshot())
        (picture.name, picture.lifetime) = ("The reminder", .keepAlways)
        add(picture)
        made.links.firstMatch.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        try expectOpened(title, at: "0:08")
    }

    func testALinkOpensTheSecondItWasSaid() throws {
        let server = try StandInServer()
        let title = try openLongRecording(on: server)

        // From another recording's place in the app, and again after somebody has moved on.
        app.goBack()
        app.show("Settings")
        app.open(try server.momentLink(at: 8280))
        try expectOpened(title, at: "0:08")
        app.buttons["Forward 15 seconds"].tap()
        XCTAssertTrue(app.staticTexts["0:23"].waitForExistence(timeout: 5))
        app.open(try server.momentLink(at: 8280))
        try expectOpened(title, at: "0:08")
        app.attachScreenshot(to: self, named: "Opened from a link")
        // Also when it's the first thing that was said, which is where a recording opens by itself, at its summary.
        app.open(try server.momentLink(at: 0))
        try expectOpened(title, at: "0:00")
        XCTAssertTrue(app.buttons["Transcript"].wait(for: \.isSelected, toEqual: true, timeout: 5))

        // It also starts the app, which then has to read its recordings first.
        app.terminate()
        app.open(try server.momentLink(at: 70_000))
        try expectOpened(title, at: "1:10")

        app.goBack()
        app.open(try server.momentLink(at: 8280, page: 99_999))
        let alert = app.alerts["This recording isn't on this iPhone"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "A link to a recording that isn't here")
        alert.buttons["Close"].tap()
        XCTAssertTrue(app.button(with: long).waitForExistence(timeout: 5))
    }

    // MARK: - Steps

    private var long: String { app.length(seconds: 176) }

    private var toDo: XCUIElement { app.buttons["Call the dentist"] }

    /// Presses "Add to Reminders". To VoiceOver it's an action of the to-do, so the tree doesn't say where it is.
    private func offer() throws { try app.coordinate(ofWord: "Add to Reminders", in: toDo).tap() }

    /// Reminders, in the share sheet.
    private var choice: XCUIElement { app.cells["Reminders"].firstMatch }

    /// Ends in the long recording, with its summary.
    /// - Returns: the page's title.
    private func openLongRecording(on server: StandInServer) throws -> String {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.button(with: long).waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        app.button(with: long).tap()
        XCTAssertTrue(toDo.waitForExistence(timeout: 5))
        return app.pageTitle
    }

    /// A link doesn't play by itself, so the time stays where it opened.
    private func expectOpened(_ title: String, at time: String, line: UInt = #line) throws {
        let elapsed = app.staticTexts.matching(identifier: "elapsed").matching(NSPredicate(format: "label == %@", time)).firstMatch
        XCTAssertTrue(elapsed.waitForExistence(timeout: 10), line: line)
        XCTAssertEqual(app.pageTitle, title, line: line)
        XCTAssertTrue(app.buttons["Play"].exists, line: line)
        XCTAssertFalse(app.navigationBars["Pairing link"].exists, line: line)
    }
}
