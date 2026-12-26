import XCTest

/// The intent is the project's plan for samples: somebody without a pendant and without a server
/// can try every feature. The samples say what they are on every screen, never mix with the
/// person's own recordings, never go to a server, and leaving them returns the app as it was.
@MainActor
final class SampleUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws { continueAfterFailure = false }

    func testTriesEveryFeatureWithoutAPendantOrAServer() throws {
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        app.buttons["Try sample recordings"].tap()

        // The pendant connects and syncs by itself.
        XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 20))
        for time in ["8:12", "2:40"] {
            XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", time)).firstMatch.exists, time)
        }
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample recordings")

        app.staticTexts["19 sec"].tap()
        XCTAssertTrue(line("Okay, no problem.").waitForExistence(timeout: 5))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample transcript")
        // "tomorrow" is said at 7.44 seconds, and the line it is in starts at 5.69.
        let word = try app.coordinate(ofWord: "tomorrow")
        let tapped = Date.now
        word.tap()
        let heard = try app.seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 7)
        XCTAssertLessThanOrEqual(Double(heard), 7.44 + Date.now.timeIntervalSince(tapped))
        app.buttons["Share"].tap()
        XCTAssertTrue(app.shareSheet.waitForExistence(timeout: 20))
        app.attachScreenshot(to: self, named: "Sharing a sample")
        app.closeShareSheet()
        app.goBack()

        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("dentist")
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample search")
        result.tap()
        XCTAssertTrue(line("Remember to buy coffee").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:08")
        assertSaysTheyAreSamples()
        app.goBack()

        let question = "When can I pick up the car?"
        // Coming back from a result, iOS 26 has the field in the menu again, behind Search.
        if !field.waitForExistence(timeout: 2) { app.show("Search") }
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "dentist".count) + question)
        let ask = app.buttons["Ask “\(question)”"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["1 recording"].waitForExistence(timeout: 5))
        ask.tap()
        XCTAssertTrue(app.staticTexts["If they have the part, you can pick the car up after lunch."].waitForExistence(timeout: 5))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample answer")
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'It depends on the part'")).firstMatch.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        assertSaysTheyAreSamples()
        app.goBack()
        app.goBack()

        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Try sample recordings"].exists)
        // Nothing here leads to the real server's pairing.
        XCTAssertFalse(app.buttons["Server"].exists)
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample settings")

        app.buttons["Leave samples"].tap()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Recordings"].isSelected)
        XCTAssertFalse(app.staticTexts["Sample recordings"].exists)
        XCTAssertFalse(app.staticTexts["19 sec"].exists)
        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
    }

    func testSamplesStayApartFromTheRecordingsAndTheServer() async throws {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.buttons["Disconnect from server"].waitForExistence(timeout: 10))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        let backedUp = pages.stored

        let open = app.buttons["Try sample recordings"]
        for _ in 0..<3 where !open.isHittable { app.swipeUp() }
        app.attachScreenshot(to: self, named: "The way to the samples in Settings")
        open.tap()
        XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 20))
        // The person's own are under the samples, not among them.
        XCTAssertFalse(app.staticTexts["2 min, 56 sec"].exists)
        // Nor can VoiceOver read them there, such as the backup on the Settings underneath.
        XCTAssertFalse(app.staticTexts["Backed up"].exists)
        app.staticTexts["19 sec"].tap()
        XCTAssertTrue(line("Okay, no problem.").waitForExistence(timeout: 5))
        app.goBack()

        // Files made to share samples are among the samples too, and go with them.
        app.buttons["Select recordings"].tap()
        // The one that was only opened is not picked.
        XCTAssertTrue(app.staticTexts["Select recordings"].waitForExistence(timeout: 5))
        app.staticTexts["19 sec"].tap()
        app.staticTexts["12 sec"].tap()
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: 5))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Selecting samples")
        app.buttons["Share"].tap()
        XCTAssertTrue(app.shareSheet.waitForExistence(timeout: 20))
        let shared = try app.temporaryFiles(in: "Samples").filter { ["m4a", "txt"].contains($0.pathExtension) }
        XCTAssertEqual(shared.map(\.pathExtension), ["m4a", "txt", "m4a", "txt"])
        XCTAssertEqual(try app.temporaryFiles(in: "Shared"), [])
        app.closeShareSheet()

        app.buttons["Leave samples"].tap()
        XCTAssertTrue(open.waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)
        XCTAssertEqual(try app.temporaryFiles(in: "Samples"), [])
        app.swipeDown()
        app.buttons["Sync now"].tap()
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 20))
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts["2 min, 56 sec"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["19 sec"].exists)
        XCTAssertEqual(pages.stored, backedUp)
        // 2026 is the storage that every sample page and request names.
        XCTAssertEqual(server.requests.filter { $0.contains("storage_instance=2026") }, [])

        // A pairing link is about the real app, so it ends the samples first.
        app.show("Settings")
        for _ in 0..<3 where !open.isHittable { app.swipeUp() }
        open.tap()
        XCTAssertTrue(app.buttons["Leave samples"].waitForExistence(timeout: 5))
        XCUIDevice.shared.system.open(URL(string: "wordfob://pair?server=https%3A%2F%2Frecorder.example.com&code=Kx7Qw9Tb")!)
        XCTAssertTrue(app.staticTexts["recorder.example.com"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Leave samples"].exists)
        app.buttons["Cancel"].tap()
    }

    private var elapsed: XCUIElement { app.staticTexts["elapsed"] }

    private func assertSaysTheyAreSamples(line: UInt = #line) {
        XCTAssertTrue(app.staticTexts["Sample recordings"].isHittable, line: line)
        XCTAssertTrue(app.buttons["Leave samples"].isHittable, line: line)
    }

    /// The first line that starts with these words.
    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }
}
