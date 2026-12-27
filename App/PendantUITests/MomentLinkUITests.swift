import XCTest

/// The intent is the approved idea "Send an action item to Apple Reminders": the link in a reminder opens
/// the recording at the second the item was said.
@MainActor
final class MomentLinkUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws { continueAfterFailure = false }

    func testALinkOpensTheSecondItWasSaid() async throws {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        let long = app.staticTexts["2 min, 56 sec"].firstMatch
        if !long.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
        let server = try await StandInServer()
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        long.tap()
        XCTAssertTrue(app.staticTexts["elapsed"].waitForExistence(timeout: 5))
        let title = app.pageTitle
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
        XCTAssertTrue(long.waitForExistence(timeout: 5))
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
