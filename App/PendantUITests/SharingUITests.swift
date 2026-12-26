import AVFoundation
import XCTest

/// The intent is the roadmap's "Export from the iPhone and the server": the system's share sheet gets
/// one recording or several, as sound and words, and the app keeps no copy, not even after a crash.
@MainActor
final class SharingUITests: XCTestCase {
    private let app = XCUIApplication()
    /// 15 repeats of the simulated pendant's speech, and 3.
    private let long = "2 min, 56 sec", short = "35 sec"

    override func setUp() async throws {
        continueAfterFailure = false
        app.launch()
        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.syncPendant()
            app.show("Recordings")
        }
    }

    func testSharesAnOpenRecordingAndKeepsNoCopy() async throws {
        let server = try await StandInServer()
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
        let duration = try await AVURLAsset(url: files[0]).load(.duration).seconds
        XCTAssertEqual(duration, 15 * 11.74, accuracy: 0.001)
        let words = try String(contentsOf: files[1], encoding: .utf8)
        XCTAssertEqual(words.components(separatedBy: "call the dentist").count - 1, 15)
        closeSheet()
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

    func testSharesSeveralRecordings() async throws {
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
        closeSheet()
        try waitUntilNothingIsLeft()

        // They stay selected, to share them another way.
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: 5))
        app.buttons["Cancel"].tap()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
    }

    func testSaysWhatIsLeftOutBeforeItShares() async throws {
        // It has the recordings and no transcript of them yet.
        let server = try await StandInServer()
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

    private var sheet: XCUIElement { app.otherElements["ActivityListView"].firstMatch }

    private func closeSheet() {
        // From iOS 26 on it has no button for it, and closes when something beside it is pressed.
        let close = app.buttons["Close"].firstMatch
        if close.exists { close.tap() } else { app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.1)).tap() }
        XCTAssertTrue(sheet.waitForNonExistence(timeout: 5))
    }

    /// What the app has made to share. The simulator keeps every app's folder beside this test's own.
    private func sharedFiles() throws -> [URL] {
        let apps = URL(filePath: NSHomeDirectory()).deletingLastPathComponent()
        let folders = try FileManager.default.contentsOfDirectory(at: apps, includingPropertiesForKeys: nil)
        let files = folders.compactMap { FileManager.default.enumerator(at: $0.appending(path: "tmp/Shared"), includingPropertiesForKeys: nil) }
            .flatMap { $0.compactMap { $0 as? URL } }
        return files.filter { !$0.hasDirectoryPath }.sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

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
