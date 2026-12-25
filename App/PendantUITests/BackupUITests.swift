import XCTest

/// Drives the real app, a simulated pendant and a stand-in server. The intents are the roadmap's
/// "Automatic upload, with a clear backed-up status" and the words DESIGN.md fixes for it.
@MainActor
final class BackupUITests: XCTestCase {
    private let app = XCUIApplication()
    private let labels = ["Backed up", "Backing up", "Waiting to back up", "Server not reachable"]

    override func setUp() async throws {
        continueAfterFailure = false
        app.launch()
        forgetServer()
    }

    override func tearDown() async throws {
        XCUIDevice.shared.appearance = .light
    }

    func testBacksUpByItselfAfterASync() async throws {
        syncPendant()
        // No server is set up, so nothing is said about a backup.
        for label in labels { XCTAssertFalse(app.staticTexts[label].exists, label) }
        XCTAssertEqual(app.images.matching(identifier: "Backed up").count, 0)
        attachScreenshots(named: "No server")

        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        server.holdAnswers()
        connect(to: server)
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 5))
        attachScreenshots(named: "Backing up")
        // The first of the two uploads finishes the two older recordings.
        server.releaseAnswers(andHoldMore: true)
        XCTAssertTrue(text(matching: "label BEGINSWITH '2 of '").waitForExistence(timeout: 10))
        attachScreenshots(named: "Backing up, two done")
        server.releaseAnswers()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertTrue(text(matching: "label BEGINSWITH 'Today at '").exists)
        XCTAssertFalse(app.staticTexts["Waiting to back up"].exists)
        XCTAssertGreaterThanOrEqual(app.images.matching(identifier: "Backed up").count, 3)
        attachScreenshots(named: "Backed up")
        attach(pages.stored.sorted().joined(separator: "\n"), named: "Pages on the server")

        // True without the server, so it stays.
        let time = text(matching: "label BEGINSWITH 'Today at '").label
        server.stop()
        app.terminate()
        app.launch()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 10))
        XCTAssertEqual(text(matching: "label BEGINSWITH 'Today at '").label, time)
    }

    func testSaysWhatItWaitsForAndGoesOnByItself() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(next: .answerLost, .serverError)
        syncPendant()
        connect(to: server)
        // The answer to the first upload was lost, so the same pages arrive again.
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        XCTAssertEqual(pages.uploads.count, 2)
        XCTAssertEqual(pages.uploads[0], pages.uploads[1])
        attachScreenshots(named: "Server error")

        server.stop()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 20))
        XCTAssertEqual(app.staticTexts.matching(identifier: "Server not reachable").count, 1)
        XCTAssertGreaterThanOrEqual(app.staticTexts.matching(identifier: "Waiting to back up").count, 3)
        attachScreenshots(named: "Server not reachable")

        try await server.listen()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 45))
    }

    func testAServerThatWasRestoredGetsBackWhatItLost() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        syncPendant()
        connect(to: server)
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        let all = pages.stored
        let uploads = pages.uploads.count

        let lost = Set(all.sorted().prefix(20))
        pages.lose(lost)
        server.restoreId = "r2"
        reopen()
        wait(for: "the lost pages to arrive again") { pages.stored == all }
        attach(server.requests.joined(separator: "\n"), named: "Requests")
        // It asks again if iOS suspended the app before the answer came.
        XCTAssertEqual(Set(pages.checks.map(Set.init)), [all])
        XCTAssertEqual(pages.uploads.dropFirst(uploads).map(Set.init), [lost])
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 10))
    }

    func testAPageTheServerRefusesIsReported() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .mismatch)
        syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label BEGINSWITH \"Your server couldn't confirm part of\"").waitForExistence(timeout: 20))
        XCTAssertFalse(app.staticTexts["Backed up"].exists)
        let refused = pages.uploads[0][0]
        XCTAssertEqual(pages.uploads.count { $0.contains(refused) }, 2)
        XCTAssertFalse(pages.stored.contains(refused))
        attachScreenshots(named: "Refused page")

        pages.fail(always: nil)
        reopen()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertTrue(pages.stored.contains(refused))
    }

    func testARevokedIPhoneStopsAndSaysWhatToDo() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))

        server.revoke()
        XCTAssertTrue(text(matching: "label CONTAINS 'no longer accepts this iPhone. Connect again with a new code.'").waitForExistence(timeout: 20))
        XCTAssertTrue(app.staticTexts["Waiting to back up"].firstMatch.exists)
        attachScreenshots(named: "Revoked")
        // The next try would have come within 20 seconds.
        let requests = server.requests.count
        let another = expectation(for: NSPredicate { _, _ in server.requests.count > requests }, evaluatedWith: nil)
        another.isInverted = true
        await fulfillment(of: [another], timeout: 25)
    }

    func testGoesOnWhileTheAppIsSuspended() async throws {
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        XCTAssertEqual(pages.stored, [])

        // No answer comes before iOS has suspended the app.
        server.holdAnswers()
        pages.fail(always: nil)
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackgroundSuspended, timeout: 60))
        attach("\(pages.stored.count) pages on the server when iOS suspended the app", named: "Suspended")
        server.releaseAnswers()
        wait(for: "every page to arrive without the app in front") { Set(pages.uploads.joined()) == pages.stored && pages.stored.count > 256 }
        XCTAssertNotEqual(app.state, .runningForeground)

        let uploads = pages.uploads.count
        app.activate()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        attach("\(uploads) uploads before the app was opened again, \(pages.uploads.count) after", named: "Uploads")
    }

    func testReadsWellAtTheLargestTextSize() async throws {
        syncPendant()
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        connect(to: server)
        app.terminate()
        app.launchArguments = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        scrollThroughHome(named: "Largest text, server error")
        server.stop()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 30))
        scrollThroughHome(named: "Largest text, server not reachable")
        pages.fail(always: nil)
        server.holdAnswers()
        try await server.listen()
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 10))
        attachScreenshots(named: "Largest text, backing up")
        server.releaseAnswers()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 30))
        scrollThroughHome(named: "Largest text, backed up")
    }

    // MARK: Steps

    private func syncPendant() {
        app.buttons["Connect pendant"].tap()
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
    }

    private func connect(to server: StandInServer) {
        openServerScreen()
        for (field, text) in [("Address", server.address), ("Code", StandInServer.code)] {
            app.textFields[field].tap()
            app.textFields[field].typeText(text)
        }
        app.buttons["Connect to server"].tap()
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.navigationBars.buttons.firstMatch.tap()
    }

    /// The Keychain outlives the app, so an earlier run can leave a pairing.
    private func forgetServer() {
        openServerScreen()
        for title in ["Disconnect from server", "Forget server"] where app.buttons[title].exists {
            app.buttons[title].tap()
            XCTAssertTrue(app.sheets.buttons[title].waitForExistence(timeout: 5))
            app.sheets.buttons[title].tap()
        }
        XCTAssertTrue(app.buttons["Scan QR code"].waitForExistence(timeout: 5))
        app.navigationBars.buttons.firstMatch.tap()
    }

    private func openServerScreen() {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Server,' OR label == 'Server'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(app.navigationBars["Server"].waitForExistence(timeout: 5))
    }

    private func reopen() {
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
    }

    private func text(matching format: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: format)).firstMatch
    }

    private func wait(for something: String, until condition: @escaping @Sendable () -> Bool) {
        let met = expectation(for: NSPredicate { _, _ in condition() }, evaluatedWith: nil)
        met.expectationDescription = something
        wait(for: [met], timeout: 60)
    }

    // MARK: Pictures

    /// In light and in dark.
    private func attachScreenshots(named name: String) {
        for (appearance, suffix) in [(XCUIDevice.Appearance.dark, ", dark"), (.light, "")] {
            XCUIDevice.shared.appearance = appearance
            let picture = XCTAttachment(screenshot: app.screenshot())
            picture.name = name + suffix
            picture.lifetime = .keepAlways
            add(picture)
        }
    }

    private func scrollThroughHome(named name: String) {
        for part in 1...4 {
            attachScreenshots(named: "\(name) \(part)")
            app.swipeUp(velocity: .slow)
        }
        for _ in 1...4 { app.swipeDown() }
    }

    private func attach(_ text: String, named name: String) {
        let attachment = XCTAttachment(string: text)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
