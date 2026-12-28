import AVFoundation
import SQLite3
import os
import XCTest

/// The intent is the roadmap's "Export from the iPhone and the server": the system's share sheet gets
/// one recording or several, as sound and words, and the app keeps no copy, not even after a crash.
@MainActor
final class SharingUITests: UITestCase {
    private let app = XCUIApplication()
    /// 15 repeats of the simulated pendant's speech, and 3.
    private var long: String { app.length(seconds: 176) }
    private var short: String { app.length(seconds: 35) }

    private func openRecordings() {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testSharesAnOpenRecordingAndKeepsNoCopy() throws {
        openRecordings()
        let server = try StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.buttons["Share"].waitForExistence(timeout: 5))
        XCTAssertEqual(try sharedFiles(), [])
        app.attachScreenshot(to: self, named: "Recording")
        app.buttons["Share"].tap()
        XCTAssertTrue(sheet.waitForExistence(timeout: 20))
        app.attachScreenshot(to: self, named: "Sharing one")

        let files = try sharedFiles()
        XCTAssertEqual(files.map(\.pathExtension), ["m4a", "txt"])
        let duration = OSAllocatedUnfairLock(initialState: 0.0), loaded = expectation(description: "the length")
        Task { [sound = files[0]] in
            let length = try? await AVURLAsset(url: sound).load(.duration).seconds
            duration.withLock { $0 = length ?? 0 }
            loaded.fulfill()
        }
        wait(for: [loaded], timeout: 10)
        XCTAssertEqual(duration.withLock { $0 }, 15 * 11.74, accuracy: 0.001)
        let words = try String(contentsOf: files[1], encoding: .utf8)
        XCTAssertEqual(words.components(separatedBy: "call the dentist").count - 1, 15)
        app.closeShareSheet()
        try waitUntilNothingIsLeft()

        app.buttons["Share"].tap()
        XCTAssertTrue(sheet.waitForExistence(timeout: 20))
        // As in a crash, the app has no chance to clean up.
        app.terminate()
        XCTAssertNotEqual(try sharedFiles(), [])
        app.launch()
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(try sharedFiles(), [])
    }

    func testSharesSeveralRecordings() throws {
        openRecordings()
        app.buttons["Select recordings"].tap()
        XCTAssertTrue(app.buttons["Share"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Share"].isEnabled)
        XCTAssertFalse(app.tabBars.buttons["Settings"].exists)
        for length in [long, short] { app.staticTexts[length].firstMatch.tap() }
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Selecting")
        app.buttons["Share"].tap()
        XCTAssertTrue(sheet.waitForExistence(timeout: 20))
        XCTAssertEqual(try sharedFiles().map(\.pathExtension), ["m4a", "m4a"])
        app.attachScreenshot(to: self, named: "Sharing two")
        app.closeShareSheet()
        try waitUntilNothingIsLeft()

        // They stay selected, to share them another way.
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: 5))
        app.buttons["Cancel"].tap()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
    }

    /// A row that was opened before is picked like any other, and not opened again.
    func testPicksRecordingsAfterOneWasOpened() {
        openRecordings()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        app.goBack()
        app.buttons["Select recordings"].tap()
        XCTAssertTrue(app.staticTexts["0 selected"].waitForExistence(timeout: 5))
        for (length, status) in [(long, "1 selected"), (short, "2 selected")] {
            app.staticTexts[length].firstMatch.tap()
            XCTAssertTrue(app.staticTexts[status].waitForExistence(timeout: 5), status)
        }
        app.buttons["Cancel"].tap()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        app.staticTexts[short].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
    }

    func testSaysWhatIsLeftOutBeforeItShares() throws {
        openRecordings()
        // It has the recordings and no transcript of them yet.
        let server = try StandInServer()
        connect(to: server)
        app.buttons["Select recordings"].tap()
        for length in [long, short] { app.staticTexts[length].firstMatch.tap() }
        app.buttons["Share"].tap()
        let question = app.alerts["Something is left out"]
        XCTAssertTrue(question.waitForExistence(timeout: 20))
        XCTAssertTrue(question.staticTexts["2 recordings go without a transcript, because your server hasn't made one."].exists)
        app.attachScreenshot(to: self, named: "Something is left out")
        question.buttons["Cancel"].tap()
        try waitUntilNothingIsLeft()
        XCTAssertFalse(sheet.exists)

        app.buttons["Share"].tap()
        XCTAssertTrue(question.waitForExistence(timeout: 20))
        question.buttons["Share anyway"].tap()
        XCTAssertTrue(sheet.waitForExistence(timeout: 20))
        XCTAssertEqual(try sharedFiles().map(\.pathExtension), ["m4a", "m4a"])
    }

    /// Nobody shares a recording that is deleted while the app asks or while the sheet is open.
    func testTakesBackWhatIsDeletedElsewhere() throws {
        app.launchArguments = ["-NothingSaved", "-EmptyStoreID", UUID().uuidString]
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        let server = try StandInServer()
        let deletions = StandInDeletions(on: server)
        connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 10))
        let request = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()

        app.buttons["Select recordings"].tap()
        for length in [long, short] { app.staticTexts[length].firstMatch.tap() }
        app.buttons["Share"].tap()
        let question = app.alerts["Something is left out"]
        XCTAssertTrue(question.waitForExistence(timeout: 20))
        XCTAssertNotEqual(try sharedFiles(), [])
        deletions.delete(SimulatedRecording.short.pages, knownFrom: request)
        comeBack()
        XCTAssertTrue(question.waitForNonExistence(timeout: 20))
        try waitUntilNothingIsLeft()
        XCTAssertFalse(sheet.exists)
        XCTAssertFalse(app.staticTexts[short].exists)
        app.attachScreenshot(to: self, named: "A question that was taken back")

        app.buttons["Cancel"].tap()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.buttons["Share"].waitForExistence(timeout: 5))
        app.buttons["Share"].tap()
        XCTAssertTrue(sheet.waitForExistence(timeout: 20))
        deletions.delete(SimulatedRecording.long.pages, knownFrom: request)
        comeBack()
        XCTAssertTrue(sheet.waitForNonExistence(timeout: 20))
        try waitUntilNothingIsLeft()
        XCTAssertTrue(app.buttons["Select recordings"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[long].exists)
        app.attachScreenshot(to: self, named: "A sheet that was taken back")
    }

    func testSaysWhatToDoWhenSavedAudioCantBeRead() throws {
        let storeID = UUID()
        app.launchArguments = ["-NothingSaved", "-EmptyStoreID", storeID.uuidString]
        app.launch()
        app.syncPendant()
        app.show("Recordings")
        app.buttons["Select recordings"].tap()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["1 selected"].waitForExistence(timeout: 5))

        let store = try XCUIApplication.temporaryPageStore(id: storeID)
        var db: OpaquePointer?
        defer { sqlite3_close(db) }
        XCTAssertEqual(sqlite3_open_v2(store.path, &db, SQLITE_OPEN_READWRITE, nil), SQLITE_OK)
        sqlite3_busy_timeout(db, 2000)
        // Leave the listed recordings in memory, but make the next read of their pages fail.
        XCTAssertEqual(sqlite3_exec(db, "ALTER TABLE page RENAME TO unreadable_page", nil, nil, nil), SQLITE_OK)
        defer { XCTAssertEqual(sqlite3_exec(db, "ALTER TABLE unreadable_page RENAME TO page", nil, nil, nil), SQLITE_OK) }
        app.buttons["Share"].tap()
        let alert = app.alerts["Can't share this now"]
        XCTAssertTrue(alert.waitForExistence(timeout: 10))
        app.attachScreenshot(to: self, named: "Can't share this now")
        XCTAssertTrue(alert.staticTexts["Your recordings are still here. Reopen the app, then try sharing again."].exists, alert.debugDescription)
        XCTAssertFalse(sheet.exists)
        XCTAssertEqual(try sharedFiles(), [])
        alert.buttons["Close"].tap()
        XCTAssertTrue(alert.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["1 selected"].exists)
    }

    /// The app asks for deletions when it comes to the front.
    private func comeBack() {
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
    }

    private var sheet: XCUIElement { app.shareSheet }

    /// What the app has made to share.
    private func sharedFiles() throws -> [URL] { try app.files(in: "tmp/Shared") }

    private func waitUntilNothingIsLeft() throws {
        let deadline = Date.now + 5
        while try !sharedFiles().isEmpty, .now < deadline { usleep(50_000) }
        XCTAssertEqual(try sharedFiles(), [])
    }

    private func connect(to server: StandInServer) {
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
        app.show("Recordings")
    }
}
