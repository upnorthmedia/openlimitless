import XCTest

/// The intent is the approved idea "Send an action item to Apple Reminders": one tap offers it, its words can
/// be changed first, nothing is added without the owner's tap, and the link in the reminder opens the
/// recording at the second the item was said.
@MainActor
final class RemindersUITests: XCTestCase {
    private let app = XCUIApplication()
    private let reminders = XCUIApplication(bundleIdentifier: "com.apple.reminders")

    override func setUp() async throws { continueAfterFailure = false }

    /// Uses Apple's own app, because only that shows what it makes of the words and the link.
    func testAnActionItemBecomesAReminderThatLeadsBack() async throws {
        reminders.launch()
        if reminders.buttons["Continue"].waitForExistence(timeout: 3) { reminders.buttons["Continue"].tap() }
        // As on an iPhone where nobody has read yet where the words go.
        app.launchArguments = ["-KnowsWhereRemindersGo", "NO"]
        let server = try await StandInServer()
        let title = try openLongRecording(on: server)

        let button = app.buttons["Add “Call the dentist” to Reminders"]
        button.tap()
        let question = app.alerts["Add this to Reminders?"]
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        XCTAssertTrue(question.staticTexts.matching(NSPredicate(format: "label CONTAINS 'go to Apple'")).firstMatch.exists)
        app.attachScreenshot(to: self, named: "Said once")
        question.buttons["Cancel"].tap()
        XCTAssertFalse(choice.waitForExistence(timeout: 2))
        button.tap()
        question.buttons["Continue"].tap()
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        // Its pictures come in after it.
        sleep(2)
        app.attachScreenshot(to: self, named: "Share sheet")
        let form = app.navigationBars["Reminders"]
        choice.tap()
        XCTAssertTrue(form.waitForExistence(timeout: 10))
        form.buttons["Cancel"].tap()
        XCTAssertTrue(form.waitForNonExistence(timeout: 5))

        // It isn't said a second time, also after the app was closed.
        app.terminate()
        app.launchArguments = []
        app.launch()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(button.waitForExistence(timeout: 5))
        button.tap()
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        XCTAssertFalse(question.exists)
        choice.tap()
        XCTAssertTrue(form.waitForExistence(timeout: 10))
        let words = app.textFields["Title"].firstMatch
        XCTAssertTrue(try XCTUnwrap(words.value as? String).hasPrefix("Call the dentist"))
        // Before the first letter, in words that no earlier run has left in this simulator.
        let own = "Ask \(Int.random(in: 1000...9999)) "
        words.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: 1, dy: 8)).tap()
        app.typeText(own)
        app.attachScreenshot(to: self, named: "Words changed in Reminders")
        form.buttons["Done"].tap()
        XCTAssertTrue(form.waitForNonExistence(timeout: 10))

        reminders.activate()
        let made = reminders.cells.matching(NSPredicate(format: "label CONTAINS %@", own)).firstMatch
        if !made.waitForExistence(timeout: 5) {
            attachTree(of: reminders, named: "Reminders")
            reminders.cells.matching(NSPredicate(format: "label BEGINSWITH 'Reminders'")).firstMatch.tap()
        }
        XCTAssertTrue(made.waitForExistence(timeout: 5))
        XCTAssertTrue(made.label.contains("Call the dentist"), made.label)
        // The one whose form was closed without adding it is not there.
        XCTAssertFalse(reminders.cells.matching(NSPredicate(format: "label BEGINSWITH 'Call the dentist'")).firstMatch.exists)
        attachTree(of: reminders, named: "Reminders with it")
        let picture = XCTAttachment(screenshot: reminders.screenshot())
        (picture.name, picture.lifetime) = ("The reminder", .keepAlways)
        add(picture)
        made.links.firstMatch.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        try expectOpened(title, at: "0:08")
    }

    func testALinkOpensTheSecondItWasSaid() async throws {
        let server = try await StandInServer()
        let title = try openLongRecording(on: server)
        // The request says how the app knows the recording, and the examples how far into it things are said.
        let request = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        func link(at milliseconds: Int, page: Int? = nil) throws -> URL {
            let asked = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
            let key = try ["pendant_id", "storage_instance", "first_page"].map { name in
                try XCTUnwrap(asked.first { $0.name == name }?.value)
            }
            return URL(string: "wordfob://recording/\(key[0])/\(key[1])/\(page.map(String.init) ?? key[2])?at=\(milliseconds)")!
        }

        // From another recording's place in the app, and again after somebody has moved on.
        app.goBack()
        app.show("Settings")
        app.open(try link(at: 8280))
        try expectOpened(title, at: "0:08")
        app.buttons["Forward 15 seconds"].tap()
        XCTAssertTrue(app.staticTexts["0:23"].waitForExistence(timeout: 5))
        app.open(try link(at: 8280))
        try expectOpened(title, at: "0:08")
        app.attachScreenshot(to: self, named: "Opened from a link")

        // It also starts the app, which then has to read its recordings first.
        app.terminate()
        app.open(try link(at: 70_000))
        try expectOpened(title, at: "1:10")

        app.goBack()
        app.open(try link(at: 8280, page: 99_999))
        let alert = app.alerts["This recording isn't on this iPhone"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "A link to a recording that isn't here")
        alert.buttons["Close"].tap()
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
    }

    // MARK: - Steps

    private let long = "2 min, 56 sec"

    /// Reminders, in the share sheet.
    private var choice: XCUIElement { app.cells["Reminders"].firstMatch }

    private func attachTree(of app: XCUIApplication, named name: String) {
        let tree = XCTAttachment(string: app.debugDescription)
        (tree.name, tree.lifetime) = (name, .keepAlways)
        add(tree)
    }

    /// Ends in the long recording, with its summary.
    /// - Returns: the page's title.
    private func openLongRecording(on server: StandInServer) throws -> String {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Action items"].waitForExistence(timeout: 5))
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
