import XCTest

/// Photographs for the pull request. Never merged.
@MainActor
final class CaptureUITests: XCTestCase {
    private let app = XCUIApplication()
    private let largest = ProcessInfo.processInfo.environment["LARGEST"] != nil
    private var size: [String] {
        largest ? ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"] : []
    }

    override func setUp() async throws { continueAfterFailure = false }

    private func shot(_ name: String) {
        sleep(1)
        app.attachScreenshot(to: self, named: name)
    }

    private func drag(by part: Double) {
        let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: 0.7))
        from.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: 0.7 - part)),
                   withVelocity: .slow, thenHoldForDuration: 0.2)
    }

    private func bring(_ element: XCUIElement) {
        for _ in 0..<15 where !(element.exists && element.frame.minY > 60 && element.frame.maxY < app.frame.height - 100) {
            drag(by: 0.2)
        }
    }

    private func top() { for _ in 0..<5 { app.swipeDown() } }

    private func report(_ name: String, _ element: XCUIElement) {
        if element.exists { print("FRAME \(name) \(element.frame)") }
    }

    private func reportTexts(below element: XCUIElement) {
        guard element.exists else { return }
        for text in app.staticTexts.allElementsBoundByIndex where text.frame.minY >= element.frame.minY - 2 && text.frame.maxY <= element.frame.maxY + 2 {
            print("FRAME text \(text.frame) \(text.label)")
        }
    }

    func testSettings() async throws {
        // Set up at the usual size, where everything is near the top.
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 10))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 60))
        app.terminate()
        app.launchArguments = size
        app.launch()
        app.show("Settings")
        let connect = app.buttons["Connect pendant"]
        if connect.waitForExistence(timeout: 3) {
            bring(connect)
            shot("1 Connect button")
            connect.tap()
        }
        sleep(15)
        top()
        shot("2 Pendant card")
        let history = app.buttons["Sync history"]
        bring(history)
        report("history", history)
        shot("3 Sync history row")
        let row = app.buttons["Server"]
        bring(row)
        drag(by: 0.25)
        report("server-connected", row)
        shot("4 Server row connected")

        server.revoke()
        bring(row)
        row.tap()
        let forget = app.buttons["Forget server"]
        sleep(3)
        app.goBack()
        sleep(3)
        bring(row)
        report("server-refused", row)
        reportTexts(below: row)
        shot("5 Server row refused")
        drag(by: 0.35)
        shot("6 Server row refused, further down")
        drag(by: 0.35)
        shot("7 Server row refused, furthest down")
        _ = (pages, forget)

        app.terminate()
        app.launchArguments = []
        app.launch()
        app.forgetServer()
    }

    func testStorageBroken() {
        app.launchArguments = ["-StorageBroken"] + size
        app.launch()
        sleep(2)
        shot("8 Recordings cannot be opened")
    }

    /// Run with a database that refuses new pages.
    func testSaveFails() {
        app.launchArguments = size
        app.launch()
        let connect = app.buttons["Connect pendant"]
        XCTAssertTrue(connect.waitForExistence(timeout: 5))
        bring(connect)
        connect.tap()
        sleep(15)
        top()
        shot("9 Save failed, Recordings")
        app.show("Settings")
        top()
        shot("10 Save failed, card")
        drag(by: 0.3)
        shot("11 Save failed, card further down")
        let history = app.buttons["Sync history"]
        bring(history)
        history.tap()
        shot("12 Save failed, Sync history")
    }

    /// The script breaks the database while this waits.
    func testPlaybackFails() throws {
        app.launch()
        app.syncPendant()
        app.show("Recordings")
        let recording = app.staticTexts["2 min, 56 sec"].firstMatch
        XCTAssertTrue(recording.waitForExistence(timeout: 10))
        XCTAssertTrue(FileManager.default.createFile(atPath: "/tmp/capture-break", contents: nil))
        for _ in 0..<60 where !FileManager.default.fileExists(atPath: "/tmp/capture-broken") { sleep(1) }
        recording.tap()
        sleep(3)
        shot("13 Recording cannot be read")
    }
}
