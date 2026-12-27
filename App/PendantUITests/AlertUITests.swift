import XCTest

/// The intent is the approved plan's alerts: "pendant storage nearly full, no sync for a day, backup failing",
/// each with a switch, and none of a notification's contents "before unlock". `-ADayLasts` shortens the day.
@MainActor
final class AlertUITests: XCTestCase {
    private let app = XCUIApplication()
    private let folder = UUID().uuidString
    private let storage = "Pendant storage nearly full", noSync = "No sync for a day", backup = "Backup failing"

    override func setUp() async throws { continueAfterFailure = false }

    func testEachAlertComesWhileTheAppIsClosed() async throws {
        let server = try await StandInServer()
        StandInPages(on: server).fail(always: .serverError)
        open("-PendantTrouble", "storageFull", "-ADayLasts", "24")
        app.forgetServer()
        app.goBack()
        showAlerts()
        XCTAssertFalse(alertSwitch(backup).exists, "There is no server to back up to")
        app.goBack()
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 15))
        app.goBack()
        showAlerts()
        for name in [storage, noSync, backup] { XCTAssertEqual(alertSwitch(name).value as? String, "0", name) }
        app.attachScreenshot(to: self, named: "Alerts, all off")
        // Storage comes last, because its alert comes first.
        for name in [noSync, backup, storage] { turnOn(name) }
        app.attachScreenshot(to: self, named: "Alerts, all on")

        app.terminate()
        for title in ["Pendant storage is nearly full", "No sync for a day", "No backup for a day"] {
            waitForNotification(title)
            XCUIApplication.system.attachScreenshot(to: self, named: title)
        }

        // The switches are as they were left.
        open()
        showAlerts()
        for name in [storage, noSync, backup] { XCTAssertEqual(alertSwitch(name).value as? String, "1", name) }
    }

    func testBehindTheLockAnAlertSaysOnlyThatThereIsOne() throws {
        FaceID.enroll()
        open("-PendantTrouble", "storageFull", "-ADayLasts", "200")
        app.turnOnLock()
        showAlerts()
        // It comes after a quarter of that day. The one for a missing sync is scheduled again by every sync, which
        // would hide that it was lost.
        turnOn(storage)
        app.goBack()
        // It waits already, and the lock that stays on must leave it there.
        app.failToTurnOffLock()
        XCUIDevice.shared.press(.home)
        let words = "Something needs you. Unlock Wordfob to see it in Settings."
        waitForNotification(words)
        XCUIApplication.system.attachScreenshot(to: self, named: "An alert behind the lock")
        XCTAssertFalse(notification("Pendant storage is nearly full").exists)

        notification(words).tap()
        XCTAssertTrue(app.staticTexts["Wordfob is locked"].waitForExistence(timeout: 10))
        app.unlock()
        XCTAssertTrue(app.staticTexts["Connected"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Settings"].isSelected)
    }

    /// One that came before the lock was on still says what it's about.
    func testTurningOnTheLockTakesBackWhatIOSShows() {
        FaceID.enroll()
        open("-PendantTrouble", "storageFull", "-ADayLasts", "40")
        showAlerts()
        turnOn(storage)
        app.goBack()
        XCUIDevice.shared.press(.home)
        let title = "Pendant storage is nearly full"
        waitForNotification(title)
        app.activate()
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        openNotificationCenter()
        waitForNotification(title)
        XCUIApplication.system.attachScreenshot(to: self, named: "Notification Center before the lock")

        XCUIDevice.shared.press(.home)
        app.activate()
        app.turnOnLock()
        openNotificationCenter()
        XCUIApplication.system.attachScreenshot(to: self, named: "Notification Center with the lock on")
        XCTAssertTrue(notification(title).waitForNonExistence(timeout: 15))
    }

    func testSaysWhenIOSKeepsAlertsFromShowing() {
        open("-ADayLasts", "30")
        showAlerts()
        turnOn(noSync)
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.launch()
        for row in [settings.buttons["com.apple.settings.apps"], settings.buttons["Wordfob"], settings.buttons["NOTIFICATIONS"]] {
            settings.bringIntoView(row)
            row.tap()
        }
        let allow = settings.switches["Allow Notifications"]
        XCTAssertTrue(allow.waitForExistence(timeout: 15))
        allow.switches.firstMatch.tap()

        app.activate()
        XCTAssertTrue(app.staticTexts["Notifications are off"].waitForExistence(timeout: 15))
        XCTAssertFalse(alertSwitch(noSync).isEnabled)
        app.attachScreenshot(to: self, named: "Notifications are off")
        app.goBack()
        XCTAssertTrue(app.buttons["Alerts, Off"].waitForExistence(timeout: 15))
        showAlerts()

        app.buttons["Open Settings"].tap()
        XCTAssertTrue(allow.waitForExistence(timeout: 15))
        allow.switches.firstMatch.tap()
        app.activate()
        XCTAssertTrue(app.staticTexts["Notifications are off"].waitForNonExistence(timeout: 15))
        XCTAssertTrue(alertSwitch(noSync).isEnabled)
        XCTAssertEqual(alertSwitch(noSync).value as? String, "1")
        app.terminate()
        waitForNotification("No sync for a day")
    }

    // MARK: Steps

    private func openNotificationCenter() {
        let top = XCUIApplication.system.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0))
        top.press(forDuration: 0.1, thenDragTo: top.withOffset(CGVector(dx: 0, dy: 700)))
    }

    private func open(_ arguments: String...) {
        app.terminate()
        app.launchArguments = ["-SavedIn", folder] + arguments
        app.launch()
        app.syncPendant()
    }

    private func showAlerts() {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Alerts'")).firstMatch
        app.bringIntoView(row)
        row.tap()
        XCTAssertTrue(app.navigationBars["Alerts"].waitForExistence(timeout: 15))
    }

    private func alertSwitch(_ name: String) -> XCUIElement {
        app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch
    }

    private func turnOn(_ name: String) {
        alertSwitch(name).switches.firstMatch.tap()
        // iOS asks once, and the switch waits for the answer. With the lock on, the app is covered meanwhile, so the
        // switch may be gone for that time.
        let allow = XCUIApplication.system.alerts.buttons["Allow"]
        let on = app.switches.matching(NSPredicate(format: "label BEGINSWITH %@ AND value == '1'", name)).firstMatch
        let deadline = Date.now + 30
        while !on.exists, .now < deadline {
            if allow.exists { allow.tap() }
        }
        XCTAssertTrue(on.exists, name)
    }

    private func notification(_ words: String) -> XCUIElement {
        XCUIApplication.system.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    private func waitForNotification(_ words: String) {
        XCTAssertTrue(notification(words).waitForExistence(timeout: 60), words)
    }
}
