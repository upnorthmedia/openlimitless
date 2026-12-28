import XCTest

/// The intent is DESIGN.md's navigation rules: what each screen of the menu holds, and when
/// Recordings asks for something.
@MainActor
final class LayoutUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws { continueAfterFailure = false }

    func testTheFirstConnectionStartsInTheMiddleOfRecordings() {
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        let connect = app.buttons["Connect pendant"]
        XCTAssertTrue(connect.waitForExistence(timeout: 5))
        XCTAssertEqual(connect.frame.midY / app.frame.height, 0.55, accuracy: 0.1)
        XCTAssertEqual(app.buttons.matching(identifier: "Connect pendant").count, 1)
        app.attachScreenshot(to: self, named: "Before the first connection")
        app.connectPendant()
        XCTAssertTrue(app.staticTexts[app.length(seconds: 176)].waitForExistence(timeout: 40))
        // All is well, so nothing stands above the days.
        XCTAssertFalse(connect.exists)
        XCTAssertFalse(app.buttons["Sync now"].exists)
        app.attachScreenshot(to: self, named: "After the first sync")
    }

    func testEachScreenOfTheMenu() {
        app.launch()
        app.forgetServer()
        app.goBack()
        for section in ["Pendant", "Server", "Privacy"] { XCTAssertTrue(app.staticTexts[section].exists, section) }
        XCTAssertTrue(app.buttons["Sync history"].exists)
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)

        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search without a server")
        // Settings opens at its top, whatever was open there before.
        app.openServerScreen()
        app.show("Search")
        app.buttons["Open Settings"].tap()
        XCTAssertTrue(app.staticTexts["Pendant"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)

        app.terminate()
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["Recordings"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Recordings"].isSelected)
    }

    /// Syncs start and end by themselves, also just as someone reaches for the row under the pendant.
    func testSyncHistoryStaysInPlaceWhenASyncEnds() {
        // With nothing saved the sync copies everything, which leaves seconds to look.
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.show("Settings")
        let connect = app.buttons["Connect pendant"], history = app.buttons["Sync history"]
        XCTAssertTrue(connect.wait(for: \.isHittable, toEqual: true, timeout: 5))
        app.connectPendant()
        let copying = app.descendants(matching: .any)["Copying recordings"].firstMatch
        XCTAssertTrue(copying.waitForExistence(timeout: 20))
        // The list slides to its new height first.
        var during = history.frame
        while history.frame != during { during = history.frame }
        XCTAssertTrue(copying.exists)

        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        let after = history.frame
        XCTAssertTrue(after.contains(CGPoint(x: during.midX, y: during.midY)), "\(during) became \(after)")
    }

    func testARecordingHidesTheMenuUnderItsPlayer() {
        openSynced()
        app.staticTexts[app.length(seconds: 176)].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForNonExistence(timeout: 5))
        app.goBack()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
    }

    func testANearlyFullPendantAsksForASyncOnRecordings() {
        openSynced(with: "storageFull")
        let row = app.buttons.matching(NSPredicate(format: "label MATCHES 'Pendant storage [0-9]+% full, It stops recording when it.s full.'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Nearly full")
        app.buttons["Sync now"].tap()
        // It is still nearly full after that, so the row stays and opens Settings.
        XCTAssertTrue(app.buttons["Sync now"].wait(for: \.isEnabled, toEqual: true, timeout: 20))
        row.tap()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)
        assertNewestSyncWasAskedFor()
    }

    func testRecordingsSaysThatThePendantIsNotRecording() {
        openSynced()
        // Only the pendant's own button turns it on again.
        assertRecordingsSays("Recording is off", offering: nil, for: "recordingOff")
    }

    func testRecordingsSaysThatPairingFailed() {
        openSynced()
        assertRecordingsSays("Your pendant didn't pair", offering: "Connect pendant", for: "pairingRefused")
    }

    func testRecordingsSaysThatBluetoothIsOff() {
        openSynced()
        assertRecordingsSays("Bluetooth is off", offering: nil, for: "bluetoothOff")
    }

    func testSettingsSaysThatTheIPhoneKeepsEndingTheConnection() {
        openSynced(with: "interrupted")
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Your iPhone keeps ending the connection to the pendant. To stop that, restart your iPhone."].exists)
    }

    func testRecordingsSaysThatAudioIsMissing() {
        // A page that an earlier test saved wouldn't be missing.
        assertRecordingsSays("Some audio didn't arrive", offering: "Sync now", for: "audioMissing", and: "-NothingSaved")
    }

    func testPullingDownOnRecordingsSyncs() {
        openSynced()
        let top = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.25))
        top.press(forDuration: 0.1, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.8)))
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        assertNewestSyncWasAskedFor()
    }

    /// Ends on Recordings, connected, after the sync that starts by itself.
    private func openSynced(with trouble: String? = nil) {
        app.terminate()
        app.launchArguments = trouble.map { ["-PendantTrouble", $0] } ?? []
        app.launch()
        app.syncPendant()
        app.show("Recordings")
    }

    private func assertRecordingsSays(_ title: String, offering button: String?, for trouble: String, and argument: String? = nil) {
        app.terminate()
        app.launchArguments = ["-PendantTrouble", trouble] + [argument].compactMap(\.self)
        app.launch()
        app.connectPendant()
        XCTAssertTrue(app.staticTexts[title].waitForExistence(timeout: 40))
        for other in ["Sync now", "Connect pendant"] { XCTAssertEqual(app.buttons[other].exists, other == button, other) }
        app.attachScreenshot(to: self, named: title)
    }

    private func assertNewestSyncWasAskedFor() {
        app.buttons["Sync history"].tap()
        let newest = app.descendants(matching: .any).matching(identifier: "sync").firstMatch
        XCTAssertTrue(newest.waitForExistence(timeout: 5))
        XCTAssertTrue(newest.label.contains("Sync now"), newest.label)
    }
}
