import XCTest

/// Drives the real app, a simulated pendant and a stand-in server. The intents are the roadmap's
/// "Automatic upload, with a clear backed-up status" and the words DESIGN.md fixes for it.
@MainActor
final class BackupUITests: UITestCase {
    private let app = XCUIApplication()
    private let labels = ["Backed up", "Backing up", "Waiting to back up", "Server not reachable"]

    override func start() {
        app.launch()
        app.forgetServer()
        app.goBack()
    }

    func testBacksUpByItselfAfterASync() throws {
        app.syncPendant()
        // No server is set up, so nothing is said about a backup.
        for label in labels { XCTAssertFalse(app.staticTexts[label].exists, label) }
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[app.length(seconds: 176)].firstMatch.waitForExistence(timeout: 5))
        for label in labels { XCTAssertFalse(app.staticTexts[label].exists, label) }
        XCTAssertEqual(app.images.matching(identifier: "Backed up").count, 0)
        app.attachScreenshot(to: self, named: "No server")

        let server = try StandInServer()
        let pages = StandInPages(on: server)
        server.hold("POST /v1/pages")
        connect(to: server)
        // Pages that an earlier test backed up are asked about first.
        wait(for: "the first upload") { server.isHolding }
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Backing up")
        // The first of the two uploads finishes the two older recordings.
        server.release(andHoldMore: true)
        XCTAssertTrue(text(matching: "label BEGINSWITH '2 of '").waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "Backing up, two done")
        server.release()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertTrue(text(matching: "label BEGINSWITH 'Today at '").exists)
        let time = text(matching: "label BEGINSWITH 'Today at '").label
        app.attachScreenshot(to: self, named: "Settings, backed up")
        app.show("Recordings")
        XCTAssertTrue(app.images["Backed up"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Waiting to back up"].exists)
        XCTAssertGreaterThanOrEqual(app.images.matching(identifier: "Backed up").count, 3)
        app.attachScreenshot(to: self, named: "Backed up")
        attach(pages.stored.sorted().joined(separator: "\n"), named: "Pages on the server")

        // True without the server, so it stays.
        server.stop()
        app.terminate()
        app.launch()
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 10))
        XCTAssertEqual(text(matching: "label BEGINSWITH 'Today at '").label, time)
    }

    func testSaysWhatItWaitsForAndGoesOnByItself() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(next: .answerLost, .serverError)
        app.syncPendant()
        connect(to: server)
        // The answer to the first upload was lost, so the same pages arrive again.
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        XCTAssertEqual(pages.uploads.count, 2)
        XCTAssertEqual(pages.uploads[0], pages.uploads[1])
        app.attachScreenshot(to: self, named: "Server error")

        server.stop()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 20))
        XCTAssertEqual(app.staticTexts.matching(identifier: "Server not reachable").count, 1)
        app.attachScreenshot(to: self, named: "Settings, server not reachable")
        app.show("Recordings")
        // A list only knows the rows near the screen, and the oldest recording can start below it.
        let oldest = app.staticTexts[app.length(seconds: 106)]
        for _ in 1...4 where !oldest.exists { app.swipeUp(velocity: .slow) }
        XCTAssertGreaterThanOrEqual(app.staticTexts.matching(identifier: "Waiting to back up").count, 3)
        app.attachScreenshot(to: self, named: "Server not reachable")

        try server.listen()
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 45))
    }

    /// A try that fails must neither move the rows under the server nor take away a press it falls into.
    func testARowStaysAndOpensWhileTheBackupKeepsFailing() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        app.syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        let row = app.buttons["Word list"]
        let place = row.frame

        server.hold("POST /v1/pages")
        wait(for: "the next try") { server.isHolding }
        XCTAssertEqual(row.frame, place)
        XCTAssertTrue(app.buttons["Try again"].exists)
        app.attachScreenshot(to: self, named: "While trying again")

        // The try fails while the finger is down.
        DispatchQueue.global().asyncAfter(deadline: .now() + 2) { server.release() }
        row.press(forDuration: 4)
        XCTAssertFalse(server.isHolding)
        XCTAssertTrue(app.navigationBars["Word list"].waitForExistence(timeout: 5))
    }

    func testAServerThatWasRestoredGetsBackWhatItLost() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        app.syncPendant()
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

    func testAPageTheServerRefusesIsReported() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .mismatch)
        app.syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label BEGINSWITH \"Your server couldn't confirm part of\"").waitForExistence(timeout: 20))
        XCTAssertFalse(app.staticTexts["Backed up"].exists)
        let refused = pages.uploads[0][0]
        XCTAssertEqual(pages.uploads.count { $0.contains(refused) }, 2)
        XCTAssertFalse(pages.stored.contains(refused))
        app.attachScreenshot(to: self, named: "Refused page")

        pages.fail(always: nil)
        reopen()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertTrue(pages.stored.contains(refused))
    }

    func testARevokedIPhoneStopsAndSaysWhatToDo() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        app.syncPendant()
        connect(to: server)
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))

        server.revoke()
        XCTAssertTrue(text(matching: "label CONTAINS 'no longer accepts this iPhone. Connect again with a new code.'").waitForExistence(timeout: 20))
        XCTAssertTrue(app.staticTexts["Waiting to back up"].firstMatch.exists)
        app.attachScreenshot(to: self, named: "Revoked")
        // The next try would have come within 20 seconds.
        let requests = server.requests.count
        let another = expectation(for: NSPredicate { _, _ in server.requests.count > requests }, evaluatedWith: nil)
        another.isInverted = true
        wait(for: [another], timeout: 25)
    }

    func testGoesOnWhileTheAppIsSuspended() throws {
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        app.syncPendant()
        connect(to: server)
        app.terminate()
        openFromTheHomeScreen()
        app.show("Settings")
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        XCTAssertEqual(pages.stored, [])

        // A foreground retry can reach the server before the Home press. Leaving it on hold
        // blocks the handoff to iOS, so fail that request and hold only the uploads that follow.
        server.hold("POST /v1/pages")
        wait(for: "the foreground retry") { server.isHolding }
        XCUIDevice.shared.press(.home)
        server.release(andHoldMore: true)
        guard app.wait(for: .runningBackgroundSuspended, timeout: 60) else {
            return XCTFail("iOS did not suspend the app within 60 seconds after Home. Upload on hold: \(server.isHolding).")
        }
        XCTAssertEqual(pages.stored, [])
        pages.fail(always: nil)
        server.release()
        wait(for: "every page to arrive after suspension and before reopening the app") {
            Set(pages.uploads.joined()) == pages.stored && pages.stored.count > 256
        }
        XCTAssertNotEqual(app.state, .runningForeground)

        attach("\(pages.stored.count) pages arrived while iOS had suspended the app", named: "Suspended")

        app.activate()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
    }

    func testReadsWellAtTheLargestTextSize() throws {
        app.syncPendant()
        let server = try StandInServer()
        let pages = StandInPages(on: server)
        pages.fail(always: .serverError)
        connect(to: server)
        app.terminate()
        app.launchArguments = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        app.show("Recordings")
        let length = app.staticTexts[app.length(seconds: 35)]
        for _ in 1...4 where !length.isHittable { app.swipeUp(velocity: .slow) }
        // The words need two lines here. On one, they are cut off.
        for state in app.staticTexts.matching(identifier: "Waiting to back up").allElementsBoundByIndex {
            XCTAssertGreaterThan(state.frame.height, length.frame.height * 1.5)
        }
        app.show("Settings")
        scrollToStatus()
        XCTAssertTrue(text(matching: "label CONTAINS 'Your server had a problem.'").waitForExistence(timeout: 15))
        scrollThroughSettings(named: "Largest text, server error")
        server.stop()
        scrollToStatus()
        // By itself the app waits longer after each failed try, and it has had several here.
        showTryAgain().tap()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 10))
        scrollThroughSettings(named: "Largest text, server not reachable")
        pages.fail(always: nil)
        server.hold("POST /v1/pages")
        scrollToStatus()
        let tryAgain = showTryAgain()
        // Not before the button is in view, or the app can find the server by itself and take the button away.
        try server.listen()
        tryAgain.tap()
        // It backs up once the server has confirmed something.
        wait(for: "the first upload") { server.isHolding }
        server.release(andHoldMore: true)
        XCTAssertTrue(app.staticTexts["Backing up"].firstMatch.waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "Largest text, backing up")
        server.release()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 30))
        scrollThroughSettings(named: "Largest text, backed up")
    }

    // MARK: Steps

    /// The button is under the server's row, which can fill the screen.
    private func showTryAgain() -> XCUIElement {
        let button = app.buttons["Try again"]
        for _ in 1...4 where !button.isHittable { app.swipeUp(velocity: .slow) }
        return button
    }

    private func connect(to server: StandInServer) {
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
    }

    /// iOS never suspends an app that a test launched.
    private func openFromTheHomeScreen() {
        let homeScreen = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let icon = homeScreen.icons["Wordfob"]
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(icon.waitForExistence(timeout: 10))
        // A new app's icon goes to the first page with room for it.
        for _ in 1...3 where !icon.isHittable { homeScreen.swipeLeft() }
        icon.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
    }

    private func reopen() {
        XCUIDevice.shared.press(.home)
        if !app.wait(for: .runningBackground, timeout: 10) {
            let state = app.state
            // XCTest can still report Wordfob in front after its Home Screen icon is tappable.
            let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")
            let homeIsInFront = state == .runningForeground
                && home.state == .runningForeground
                && home.icons["Wordfob"].isHittable
            guard state == .runningBackground || state == .runningBackgroundSuspended || homeIsInFront else {
                return XCTFail("Wordfob did not leave the screen after Home (last app state: \(state)).")
            }
        }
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

    /// The largest text leaves room for little else than the pendant's card, and a list only knows
    /// the rows near the screen.
    private func scrollToStatus() {
        for _ in 1...4 where !labels.contains(where: { app.staticTexts[$0].exists }) { app.swipeUp(velocity: .slow) }
    }

    private func scrollThroughSettings(named name: String) {
        for part in 1...4 {
            app.attachScreenshot(to: self, named: "\(name) \(part)")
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
