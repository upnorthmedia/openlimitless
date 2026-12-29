import XCTest

/// The intent is the project's plan for samples: somebody without a pendant and without a server
/// can try every feature. The samples say what they are on every screen, never mix with the
/// person's own recordings, never go to a server, and leaving them returns the app as it was.
@MainActor
final class SampleUITests: UITestCase {
    private let app = XCUIApplication()
    /// A busy Mac has taken more than 5 seconds to open a recording. Nothing here is about speed.
    private let patience: TimeInterval = 20

    func testTriesEveryFeatureWithoutAPendantOrAServer() throws {
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        app.buttons["Try sample recordings"].tap()

        // The pendant connects and syncs by itself.
        XCTAssertTrue(app.button(with: app.length(seconds: 19)).waitForExistence(timeout: patience))
        for (hour, minute) in [(8, 12), (14, 40)] {
            // As this iPhone's clock writes it: "2:40 PM" or "14:40".
            let day = try XCTUnwrap(Calendar.current.date(bySettingHour: hour, minute: minute, second: 0, of: .now))
            let time = app.clock(day)
            XCTAssertTrue(app.button(with: time).exists, time)
        }
        assertSaysTheyAreSamples()
        for title in ["Three reminders", "Engine light, and a time at the garage", "Kitchen sink and garden tap"] {
            XCTAssertTrue(app.button(with: title).waitForExistence(timeout: patience), title)
        }
        // Nobody speaks in the fourth.
        let quiet = app.button(with: app.length(seconds: 8))
        XCTAssertFalse(quiet.exists)
        let wordless = app.switches["Show recordings without words"].switches.firstMatch
        wordless.tap()
        XCTAssertTrue(quiet.waitForExistence(timeout: patience))
        app.attachScreenshot(to: self, named: "Samples with the one without words")
        wordless.tap()
        XCTAssertTrue(quiet.waitForNonExistence(timeout: patience))
        // Two of them were yesterday, and an earlier day opens its recap and its to-dos when asked.
        let recap = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'You had breakfast'")).firstMatch
        XCTAssertFalse(recap.exists)
        app.buttons["Recap and 3 to-dos"].tap()
        XCTAssertTrue(recap.waitForExistence(timeout: patience))
        let item = app.buttons["Call the plumber about the kitchen sink"]
        XCTAssertTrue(item.exists)
        try assertOffersNoReminder()
        app.attachScreenshot(to: self, named: "Sample recordings")
        // "call the plumber" is said at 14.38 seconds.
        let pressed = Date.now
        item.tap()
        let said = try clockWhilePlaying()
        XCTAssertGreaterThanOrEqual(said, 14)
        XCTAssertLessThanOrEqual(Double(said), 14.38 + Date.now.timeIntervalSince(pressed))
        assertSaysTheyAreSamples()
        app.goBack()
        app.buttons["Close this day's recap"].tap()
        XCTAssertTrue(item.waitForNonExistence(timeout: patience))

        app.button(with: app.length(seconds: 19)).tap()
        XCTAssertTrue(app.buttons["Bring the car in tomorrow at nine"].waitForExistence(timeout: patience))
        XCTAssertTrue(app.staticTexts["Engine light, and a time at the garage"].exists)
        assertSaysTheyAreSamples()
        try assertOffersNoReminder()
        app.attachScreenshot(to: self, named: "Sample summary")
        app.openWords()
        XCTAssertTrue(app.button(with: "Okay, no problem.").waitForExistence(timeout: patience))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample transcript")
        app.pressName(of: app.turn(of: "Speaker 1"))
        XCTAssertTrue(app.textFields["Name"].waitForExistence(timeout: patience))
        app.textFields["Name"].tap()
        app.typeText("Emma")
        app.buttons["Save name"].tap()
        XCTAssertTrue(app.turn(of: "Emma").waitForExistence(timeout: patience))
        XCTAssertFalse(app.turn(of: "Speaker 1").exists)
        // "driving" is said at 3.92 seconds, and the line it is in starts at 0.3.
        let word = try app.coordinate(ofWord: "driving")
        let tapped = Date.now
        word.tap()
        let heard = try clockWhilePlaying()
        XCTAssertGreaterThanOrEqual(heard, 3)
        XCTAssertLessThanOrEqual(Double(heard), 3.92 + Date.now.timeIntervalSince(tapped))
        app.startCorrecting {
            // No engine made these words.
            XCTAssertFalse(app.buttons["Transcribe again"].exists)
            app.attachScreenshot(to: self, named: "The menu of a sample")
        }
        let place = app.button(with: "Hello, this is about the car.").frame.minY
        try app.correct("driving", to: "riding")
        let corrected = "Hello, this is about the car. The engine light came on yesterday when I was riding home from work."
        XCTAssertTrue(app.button(with: corrected).waitForExistence(timeout: patience))
        XCTAssertTrue(app.staticTexts["Your server heard “driving”"].exists)
        // The page stays where the words were pressed, though it plays on. The line after the next is said from 10 seconds.
        while app.buttons["Pause"].exists, try app.seconds(elapsed.label) < 11 { continue }
        XCTAssertEqual(app.button(with: corrected).frame.minY, place, accuracy: 1)
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Corrected a sample")
        app.buttons["Done"].tap()
        app.buttons["Share"].tap()
        XCTAssertTrue(app.shareSheet.waitForExistence(timeout: patience))
        app.attachScreenshot(to: self, named: "Sharing a sample")
        app.closeShareSheet()
        app.goBack()

        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: patience))
        field.tap()
        field.typeText("dentist")
        let result = app.button(with: "call the dentist")
        XCTAssertTrue(result.waitForExistence(timeout: patience))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample search")
        result.tap()
        XCTAssertTrue(app.button(with: "Remember to buy coffee").waitForExistence(timeout: patience))
        XCTAssertEqual(elapsed.label, "0:08")
        assertSaysTheyAreSamples()
        app.goBack()

        let question = "When can I pick up the car?"
        // Coming back from a result, iOS 26 has the field in the menu again, behind Search.
        if !field.waitForExistence(timeout: 2) { app.show("Search") }
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "dentist".count) + question)
        let ask = app.button(with: "Ask it as a question, “\(question)”")
        XCTAssertTrue(ask.waitForExistence(timeout: patience))
        XCTAssertTrue(app.staticTexts["Found in 1 recording"].waitForExistence(timeout: patience))
        ask.tap()
        XCTAssertTrue(app.staticTexts["If they have the part, you can pick the car up after lunch."].waitForExistence(timeout: patience))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample answer")
        app.button(with: "It depends on the part").tap()
        // It plays from so near the end that a busy Mac can miss it.
        XCTAssertTrue(app.button(with: "Okay, no problem.").waitForExistence(timeout: patience))
        assertSaysTheyAreSamples()
        app.goBack()

        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: patience))
        XCTAssertFalse(app.buttons["Try sample recordings"].exists)
        // Nothing here leads to the real server's pairing.
        XCTAssertFalse(app.buttons["Server"].exists)
        // It would be kept on that server.
        XCTAssertFalse(app.buttons["Word list"].exists)
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Sample settings")

        app.buttons["Leave samples"].tap()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: patience))
        XCTAssertTrue(app.tabBars.buttons["Recordings"].isSelected)
        XCTAssertFalse(app.staticTexts["Sample recordings"].exists)
        XCTAssertFalse(app.button(with: app.length(seconds: 19)).exists)
        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: patience))
    }

    func testSamplesStayApartFromTheRecordingsAndTheServer() throws {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.buttons["Disconnect from server"].waitForExistence(timeout: patience))
        app.goBack()
        XCTAssertTrue(app.backup("Backed up").waitForExistence(timeout: patience))
        let backedUp = pages.stored

        let open = app.buttons["Try sample recordings"]
        for _ in 0..<3 where !open.isHittable { app.swipeUp() }
        app.attachScreenshot(to: self, named: "The way to the samples in Settings")
        open.tap()
        XCTAssertTrue(app.button(with: app.length(seconds: 19)).waitForExistence(timeout: patience))
        // The person's own are under the samples, not among them.
        XCTAssertFalse(app.button(with: app.length(seconds: 176)).exists)
        // Nor can VoiceOver read them there, such as the backup on the Settings underneath.
        XCTAssertFalse(app.backup("Backed up").exists)
        app.button(with: app.length(seconds: 19)).tap()
        XCTAssertTrue(app.buttons["Bring the car in tomorrow at nine"].waitForExistence(timeout: patience))
        app.goBack()

        // Files made to share samples are among the samples too, and go with them.
        app.buttons["Select recordings"].tap()
        // The one that was only opened is not picked.
        XCTAssertTrue(app.staticTexts["0 selected"].waitForExistence(timeout: patience))
        app.button(with: app.length(seconds: 19)).tap()
        app.button(with: app.length(seconds: 12)).tap()
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: patience))
        assertSaysTheyAreSamples()
        app.attachScreenshot(to: self, named: "Selecting samples")
        app.buttons["Share"].tap()
        XCTAssertTrue(app.shareSheet.waitForExistence(timeout: patience))
        let shared = try app.files(in: "tmp/Samples").filter { ["m4a", "txt"].contains($0.pathExtension) }
        XCTAssertEqual(shared.map(\.pathExtension), ["m4a", "txt", "m4a", "txt"])
        XCTAssertEqual(try app.files(in: "tmp/Shared"), [])
        app.closeShareSheet()

        app.buttons["Leave samples"].tap()
        XCTAssertTrue(open.waitForExistence(timeout: patience))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)
        XCTAssertEqual(try app.files(in: "tmp/Samples"), [])
        // What was written about them is not kept among the person's own either. Their server's address ends in ".invalid".
        let kept = try app.files(in: "Library/Application Support/Transcripts").map { $0.path(percentEncoded: false) }
        XCTAssertEqual(kept.filter { $0.contains("invalid") }, [])
        app.swipeDown()
        app.buttons["Sync now"].tap()
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: patience))
        XCTAssertTrue(app.backup("Backed up").waitForExistence(timeout: patience))
        app.show("Recordings")
        XCTAssertTrue(app.button(with: app.length(seconds: 176)).waitForExistence(timeout: patience))
        XCTAssertFalse(app.button(with: app.length(seconds: 19)).exists)
        XCTAssertFalse(app.button(with: "Three reminders").exists)
        XCTAssertEqual(pages.stored, backedUp)
        // 2026 is the storage that every sample page and request names.
        XCTAssertEqual(server.requests.filter { $0.contains("storage_instance=2026") }, [])

        app.button(with: app.length(seconds: 176)).tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: patience))
        let title = app.pageTitle
        let request = expectation(for: NSPredicate { _, _ in server.requests.contains { $0.contains("/v1/transcript?") } }, evaluatedWith: nil)
        wait(for: [request], timeout: patience)
        let moment = try server.momentLink(at: 8280)
        app.goBack()

        // A pairing link is about the real app, so it ends the samples first.
        app.show("Settings")
        for _ in 0..<3 where !open.isHittable { app.swipeUp() }
        open.tap()
        XCTAssertTrue(app.buttons["Leave samples"].waitForExistence(timeout: patience))
        XCUIDevice.shared.system.open(URL(string: "wordfob://pair?server=https%3A%2F%2Frecorder.example.com&code=Kx7Qw9Tb")!)
        XCTAssertTrue(app.staticTexts["recorder.example.com"].waitForExistence(timeout: patience))
        XCTAssertFalse(app.buttons["Leave samples"].exists)
        app.buttons["Cancel"].tap()

        // So is a link from a reminder, to a recording that only the real app has.
        open.tap()
        XCTAssertTrue(app.buttons["Leave samples"].waitForExistence(timeout: patience))
        XCUIDevice.shared.system.open(moment)
        XCTAssertTrue(app.staticTexts["0:08"].waitForExistence(timeout: patience))
        XCTAssertEqual(app.pageTitle, title)
        XCTAssertFalse(app.buttons["Leave samples"].exists)
        app.attachScreenshot(to: self, named: "Opened from a link, with samples open")
    }

    private var elapsed: XCUIElement { app.staticTexts["elapsed"] }

    /// Where a recording is while it plays, once it has left its start. The clock and the button come from
    /// one moment: a sample lasts seconds, and a busy Mac has taken 15 to find and press "Pause".
    private func clockWhilePlaying() throws -> Int {
        func all(in element: any XCUIElementSnapshot) -> [any XCUIElementSnapshot] { [element] + element.children.flatMap(all) }
        let end = Date.now + patience
        while Date.now < end {
            let shown = all(in: try app.snapshot())
            if shown.contains(where: { $0.elementType == .button && $0.label == "Pause" }),
               let clock = shown.first(where: { $0.identifier == "elapsed" })?.label, clock != "0:00" {
                return try app.seconds(clock)
            }
        }
        struct NotPlaying: Error {}
        throw NotPlaying()
    }

    private func assertSaysTheyAreSamples(line: UInt = #line) {
        for element in [app.staticTexts["Sample recordings"], app.buttons["Leave samples"]] {
            // On a busy Mac the page before can still be sliding away, and nothing can be pressed until it has.
            XCTAssertTrue(element.wait(for: \.isHittable, toEqual: true, timeout: patience), "\(element) can't be reached", line: line)
        }
    }

    /// Its link would lead nowhere once the samples are deleted.
    private func assertOffersNoReminder(line: UInt = #line) throws {
        // The to-do is one element, so only the picture says what stands under its words.
        let written = try app.writtenOnScreen().map(\.string)
        XCTAssertTrue(written.contains { $0.contains("Said ") }, "\(written)", line: line)
        XCTAssertFalse(written.contains { $0.contains("Reminders") }, "\(written)", line: line)
    }
}
