import SQLite3
import XCTest

/// The intent is the owner's answers on deleting: from the iPhone, with or without a server, hidden at
/// once, 30 days to put it back or Delete now, and the app says who it waits for.
@MainActor
final class DeletingUITests: XCTestCase {
    private let app = XCUIApplication()
    private let store = UUID()
    /// The simulated pendant's three recordings, newest first.
    private let long = "2 min, 56 sec", short = "35 sec", oldest = "1 min, 46 sec"

    override func setUp() async throws {
        continueAfterFailure = false
        app.launchArguments = ["-NothingSaved", "-EmptyStoreID", store.uuidString]
    }

    override func tearDown() async throws { XCUIDevice.shared.appearance = .light }

    func testADeletedRecordingStaysHiddenAndCanBePutBack() throws {
        openWithoutServer()
        app.staticTexts[long].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "An open recording")
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["Delete this recording?"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["For 30 days you can put it back, under Recently deleted in Settings. Then it's erased from this iPhone."].exists)
        app.attachScreenshot(to: self, named: "Asking")
        confirm("Delete")

        // Back on the list, without it.
        XCTAssertTrue(app.staticTexts[short].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[long].exists)
        app.terminate()
        // A reminder's link starts the app, which has to know by then what is deleted.
        app.open(try linkToTheDeletedRecording())
        let alert = app.alerts["This recording was deleted"]
        XCTAssertTrue(alert.waitForExistence(timeout: 10))
        XCTAssertTrue(alert.staticTexts["You can put it back, under Recently deleted in Settings."].exists)
        app.attachScreenshot(to: self, named: "A link to a deleted recording")
        alert.buttons["Close"].tap()
        XCTAssertTrue(app.staticTexts[short].waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts[long].exists)

        openRecentlyDeleted()
        XCTAssertTrue(row(of: long).waitForExistence(timeout: 5))
        XCTAssertTrue(row(of: long).label.hasSuffix("Erased in 30 days"), row(of: long).label)
        app.attachScreenshot(to: self, named: "Recently deleted")
        button("Put back").tap()
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Nothing to put back")
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: 5))
    }

    /// Its pages stay, hidden, until the pendant has shown that it holds none of them.
    func testDeletesSeveralAndErasesOneOfThemNow() throws {
        openWithoutServer()
        let before = try savedPages()
        app.buttons["Select recordings"].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Delete"].isEnabled)
        for length in [short, oldest] { app.staticTexts[length].tap() }
        XCTAssertTrue(app.staticTexts["2 selected"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Selecting")
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["Delete 2 recordings?"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking about two")
        confirm("Delete")
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts[long].exists)
        for length in [short, oldest] { XCTAssertFalse(app.staticTexts[length].exists, length) }

        openRecentlyDeleted()
        for length in [short, oldest] { XCTAssertTrue(row(of: length).waitForExistence(timeout: 5), length) }
        // As if the pendant was last heard before it cleared its copy.
        try change("UPDATE pendant_storage SET oldest_page = 0")
        // Both were deleted at once, so the later recording is first.
        button("Delete now").tap()
        XCTAssertTrue(app.staticTexts["Delete this recording now?"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking about now")
        confirm("Delete now")
        XCTAssertTrue(row(of: short).waitForNonExistence(timeout: 5))
        XCTAssertTrue(row(of: oldest).exists)
        XCTAssertTrue(waitingLine("Waiting for your pendant").exists)
        XCTAssertEqual(try savedPages(), before)
        app.attachScreenshot(to: self, named: "Waiting for the pendant")

        // The next sync hears that the copy is gone.
        app.goBack()
        app.buttons["Sync now"].tap()
        let deadline = Date.now + 20
        while try savedPages() == before, .now < deadline { usleep(100_000) }
        let erased = try range(ofDeletionWhere: "erase_now = 1")
        XCTAssertEqual(try savedPages(), before.filter { !erased.contains($0) })
        XCTAssertLessThan(try savedPages().count, before.count)
        app.buttons["Recently deleted"].tap()
        XCTAssertTrue(row(of: oldest).waitForExistence(timeout: 5))
        XCTAssertFalse(waitingLine("Waiting for your pendant").exists)
    }

    func testTellsTheServerOnceItAnswersAndFollowsWhatOthersDelete() async throws {
        openWithoutServer()
        let server = try await StandInServer()
        let pages = StandInPages(on: server), deletions = StandInDeletions(on: server)
        connect(to: server)
        XCTAssertTrue(app.staticTexts["Backed up"].waitForExistence(timeout: 20))
        XCTAssertGreaterThan(pages.stored.count, 0)

        server.stop()
        app.show("Recordings")
        app.staticTexts[short].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["For 30 days you can put it back, under Recently deleted in Settings. Then it's erased from this iPhone and your server."].waitForExistence(timeout: 5))
        confirm("Delete")
        openRecentlyDeleted()
        XCTAssertTrue(waitingLine("Waiting for your server").waitForExistence(timeout: 5))
        XCTAssertTrue(row(of: short).exists)
        app.attachScreenshot(to: self, named: "Waiting for the server")

        try await server.listen()
        XCTAssertTrue(waitingLine("Waiting for your server").waitForNonExistence(timeout: 45))
        XCTAssertEqual(deletions.statuses, ["waiting"])
        button("Put back").tap()
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 10))
        wait(for: "the server to hear that it was put back") { deletions.statuses == ["undone"] }

        app.show("Recordings")
        app.staticTexts[short].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 10))
        deletions.deleteTheFirstOneAgain()
        // The app asks when it comes to the front, and closes what nobody should hear any more.
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.buttons["Play"].waitForNonExistence(timeout: 20))
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[short].exists)
    }

    func testAnAppThatIsOlderThanTheRecordingsSaysSoAndLeavesThemAlone() throws {
        openWithoutServer()
        app.terminate()
        let before = try savedPages()
        try change("PRAGMA user_version = 99")
        app.launch()
        let row = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Update Wordfob'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Older than the recordings")
        XCTAssertEqual(try savedPages(), before)
        XCTAssertEqual(try numbers("PRAGMA user_version"), [99])
    }

    func testRecentlyDeletedReadsWellAtTheLargestText() {
        openWithoutServer()
        app.staticTexts[short].tap()
        app.buttons["Delete"].tap()
        confirm("Delete")
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        app.show("Settings")
        app.bringIntoView(app.buttons["Recently deleted"])
        app.buttons["Recently deleted"].tap()
        XCTAssertTrue(app.navigationBars["Recently deleted"].waitForExistence(timeout: 5))
        for name in ["Put back", "Delete now"] {
            app.bringIntoView(button(name))
            XCTAssertTrue(button(name).isHittable, name)
            // One line of this size is about 65 points, so neither may need two.
            XCTAssertLessThan(button(name).frame.height, 100, name)
        }
        app.attachScreenshot(to: self, named: "Largest text")
        XCTAssertFalse(button("Put back").frame.intersects(button("Delete now").frame))
    }

    // MARK: Steps

    /// Ends on Recordings, connected to no server, with everything the pendant holds copied.
    private func openWithoutServer() {
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: 10))
    }

    private func connect(to server: StandInServer) {
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
    }

    private func openRecentlyDeleted() {
        app.show("Settings")
        app.bringIntoView(app.buttons["Recently deleted"])
        app.buttons["Recently deleted"].tap()
        XCTAssertTrue(app.navigationBars["Recently deleted"].waitForExistence(timeout: 5))
    }

    /// The question's own button. The one that asked has the same name, and is still behind it.
    private func confirm(_ title: String) {
        let button = app.sheets.buttons[title]
        XCTAssertTrue(button.waitForExistence(timeout: 5))
        button.tap()
    }

    private func row(of length: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", length)).firstMatch
    }

    /// The first row's.
    private func button(_ name: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name + " ")).firstMatch
    }

    private func waitingLine(_ title: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
    }

    private func wait(for something: String, until condition: @escaping @Sendable () -> Bool) {
        let met = expectation(for: NSPredicate { _, _ in condition() }, evaluatedWith: nil)
        met.expectationDescription = something
        wait(for: [met], timeout: 45)
    }

    // MARK: What the iPhone holds

    private func savedPages() throws -> [Int] { try numbers("SELECT page_index FROM page ORDER BY page_index") }

    private func range(ofDeletionWhere condition: String) throws -> ClosedRange<Int> {
        let ends = try numbers("SELECT first_page FROM deletion WHERE \(condition) UNION SELECT last_page FROM deletion WHERE \(condition)")
        return try XCTUnwrap(ends.min())...XCTUnwrap(ends.max())
    }

    private func linkToTheDeletedRecording() throws -> URL {
        let key = try ["device_id", "storage_instance", "first_page"].map { column in
            // SQLite has no unsigned numbers.
            String(UInt64(bitPattern: Int64(try XCTUnwrap(numbers("SELECT \(column) FROM deletion").first))))
        }
        return URL(string: "wordfob://recording/\(key[0])/\(key[1])/\(key[2])/1000/")!
    }

    private func numbers(_ query: String) throws -> [Int] {
        try withPages { db in
            var statement: OpaquePointer?
            defer { sqlite3_finalize(statement) }
            XCTAssertEqual(sqlite3_prepare_v2(db, query, -1, &statement, nil), SQLITE_OK, query)
            var numbers: [Int] = []
            while sqlite3_step(statement) == SQLITE_ROW { numbers.append(Int(sqlite3_column_int64(statement, 0))) }
            return numbers
        }
    }

    private func change(_ statement: String) throws {
        try withPages { XCTAssertEqual(sqlite3_exec($0, statement, nil, nil, nil), SQLITE_OK, statement) }
    }

    private func withPages<Result>(_ body: (OpaquePointer?) throws -> Result) throws -> Result {
        var db: OpaquePointer?
        defer { sqlite3_close(db) }
        XCTAssertEqual(sqlite3_open_v2(try XCUIApplication.temporaryPageStore(id: store).path, &db, SQLITE_OPEN_READWRITE, nil), SQLITE_OK)
        sqlite3_busy_timeout(db, 2000)
        return try body(db)
    }
}
