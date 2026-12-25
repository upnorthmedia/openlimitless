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

    func testBacksUpByItselfAfterASync() async throws {
        syncPendant()
        // No server is set up, so nothing is said about a backup.
        for label in labels { XCTAssertFalse(app.staticTexts[label].exists, label) }
        XCTAssertEqual(app.images.matching(identifier: "Backed up").count, 0)
        attachScreenshot(named: "No server")

        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        server.hold("POST /v1/pages")
        connect(to: server)
        // Pages that an earlier test backed up are asked about first.
        wait(for: "the first upload") { server.isHolding }
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 5))
        attachScreenshot(named: "Backing up")
        // The first of the two uploads finishes the two older recordings.
        server.release(andHoldMore: true)
        XCTAssertTrue(text(matching: "label BEGINSWITH '2 of '").waitForExistence(timeout: 10))
        attachScreenshot(named: "Backing up, two done")
        server.release()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertTrue(text(matching: "label BEGINSWITH 'Today at '").exists)
        XCTAssertFalse(app.staticTexts["Waiting to back up"].exists)
        XCTAssertGreaterThanOrEqual(app.images.matching(identifier: "Backed up").count, 3)
        attachScreenshot(named: "Backed up")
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
        attachScreenshot(named: "Server error")

        server.stop()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 20))
        XCTAssertEqual(app.staticTexts.matching(identifier: "Server not reachable").count, 1)
        XCTAssertGreaterThanOrEqual(app.staticTexts.matching(identifier: "Waiting to back up").count, 3)
        attachScreenshot(named: "Server not reachable")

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
        attachScreenshot(named: "Refused page")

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
        attachScreenshot(named: "Revoked")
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
        app.terminate()
        openFromTheHomeScreen()
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        XCTAssertEqual(pages.stored, [])

        // No page arrives before iOS has suspended the app.
        server.hold("POST /v1/pages")
        pages.fail(always: nil)
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackgroundSuspended, timeout: 60))
        XCTAssertEqual(pages.stored, [])
        server.release()
        wait(for: "every page to arrive without the app in front") { Set(pages.uploads.joined()) == pages.stored && pages.stored.count > 256 }
        XCTAssertNotEqual(app.state, .runningForeground)

        attach("\(pages.stored.count) pages arrived while iOS had suspended the app", named: "Suspended")

        app.activate()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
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
        scrollToStatus()
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        let length = app.staticTexts["35 sec"]
        for _ in 1...4 where !length.isHittable { app.swipeUp(velocity: .slow) }
        // The words need two lines here. On one, they are cut off.
        for state in app.staticTexts.matching(identifier: "Waiting to back up").allElementsBoundByIndex {
            XCTAssertGreaterThan(state.frame.height, length.frame.height * 1.5)
        }
        for _ in 1...4 { app.swipeDown() }
        scrollThroughHome(named: "Largest text, server error")
        server.stop()
        scrollToStatus()
        // By itself the app waits longer after each failed try, and it has had several here.
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 10))
        scrollThroughHome(named: "Largest text, server not reachable")
        pages.fail(always: nil)
        server.hold("POST /v1/pages")
        try await server.listen()
        scrollToStatus()
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 10))
        attachScreenshot(named: "Largest text, backing up")
        server.release()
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

    /// iOS never suspends an app that a test launched.
    private func openFromTheHomeScreen() {
        let homeScreen = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let icon = homeScreen.icons["Pendant"]
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(icon.waitForExistence(timeout: 10))
        // A new app's icon goes to the first page with room for it.
        for _ in 1...3 where !icon.isHittable { homeScreen.swipeLeft() }
        icon.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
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

    private func attachScreenshot(named name: String) {
        let picture = XCTAttachment(screenshot: app.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }

    /// The largest text leaves room for little else than the pendant's card, and a list only knows
    /// the rows near the screen.
    private func scrollToStatus() {
        for _ in 1...4 where !labels.contains(where: { app.staticTexts[$0].exists }) { app.swipeUp(velocity: .slow) }
    }

    private func scrollThroughHome(named name: String) {
        for part in 1...4 {
            attachScreenshot(named: "\(name) \(part)")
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
