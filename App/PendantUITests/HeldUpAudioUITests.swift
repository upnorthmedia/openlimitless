import XCTest

/// The intent is the approved plan for audio the pendant never sends: the pendant's status, the row
/// on Recordings and Sync history say how much is held up, in how many syncs, and what is saved.
@MainActor
final class HeldUpAudioUITests: XCTestCase {
    private let app = XCUIApplication()
    private let appearance = XCUIDevice.shared.appearance
    private let folder = UUID().uuidString

    override func setUp() async throws { continueAfterFailure = false }

    override func tearDown() async throws { XCUIDevice.shared.appearance = appearance }

    func testSaysWhatHasNotArrivedWhileTheAppKeepsTrying() {
        open("audioHeldUp")
        assertRecordingsSay("Some audio hasn't arrived", counting(1))
        app.buttons["Sync now"].tap()
        assertRecordingsSay("Some audio hasn't arrived", counting(2))
        app.attachScreenshot(to: self, named: "Held up, Recordings")
        assertSettingsSay("Some audio hasn't arrived", counting(2))
        app.attachScreenshot(to: self, named: "Held up, Settings")

        assertNewestSyncSays("1 page didn't arrive. About 1 second is held up, missed in 2 syncs. Everything else is saved on this iPhone.")
        app.attachScreenshot(to: self, named: "Held up, Sync history")
    }

    /// Three syncs over two connections and a day. The counts are the iPhone's own, so they
    /// outlive the app.
    func testSaysThatThePendantIsNotSendingAfterThreeMissesOverADay() {
        missTwice("audioHeldUp")
        open("audioHeldUp", and: ["-Now", "2026-03-15T10:00:00Z"])
        let detail = "About 1 second, missed in 3 syncs since yesterday. Everything else is saved on this iPhone. The pendant can't make room past it."
        assertRecordingsSay("The pendant isn't sending some audio", detail)
        app.attachScreenshot(to: self, named: "Lasting, Recordings")
        assertSettingsSay("The pendant isn't sending some audio", detail)
        app.attachScreenshot(to: self, named: "Lasting, Settings")
    }

    func testSaysWhereThePendantStopsSending() {
        missTwice("audioStops")
        open("audioStops")
        let detail = "About 1 second, missed in 3 syncs since \(march14). Audio recorded after it can't be copied."
        assertRecordingsSay("The pendant stops sending at one point", detail)
        app.attachScreenshot(to: self, named: "Stops, Recordings")
        assertSettingsSay("The pendant stops sending at one point", detail)
        app.attachScreenshot(to: self, named: "Stops, Settings")
        assertNewestSyncSays("About 1 second is held up, missed in 3 syncs. Audio recorded after it hasn't arrived either.")
        app.attachScreenshot(to: self, named: "Stops, Sync history")
    }

    /// "That everything else is saved" also holds for a pendant that first passed the part over and sent
    /// the rest, and a day later stops there. Only what it records next can't be copied.
    func testSaysWhatIsSavedWhenThePendantStopsAtAPartItPassedOver() {
        missTwice("audioHeldUp")
        open("audioStops", and: ["-Now", "2026-03-15T10:00:00Z"])
        let detail = "About 1 second, missed in 3 syncs since yesterday. Everything else is saved on this iPhone. Audio recorded from now on can't be copied."
        assertRecordingsSay("The pendant stops sending at one point", detail)
        app.attachScreenshot(to: self, named: "Stops with the rest saved, Recordings")
        assertSettingsSay("The pendant stops sending at one point", detail)
        app.attachScreenshot(to: self, named: "Stops with the rest saved, Settings")
        assertNewestSyncSays("About 1 second is held up, missed in 3 syncs. Everything else is saved on this iPhone.")
        app.attachScreenshot(to: self, named: "Stops with the rest saved, Sync history")
    }

    /// "The audio held up", all of it, "in how many syncs". Only the first part's count is known to be
    /// everyone's, because another part can have gone missing later.
    func testSaysWhoseCountItIsWhenMoreThanOnePartIsHeldUp() {
        open("moreAudioHeldUp")
        let detail = "About 3 seconds, the first part missed in 1 sync. The app keeps trying. Everything else is saved on this iPhone."
        assertRecordingsSay("Some audio hasn't arrived", detail)
        app.attachScreenshot(to: self, named: "Two parts, Recordings")
        assertSettingsSay("Some audio hasn't arrived", detail)
        app.attachScreenshot(to: self, named: "Two parts, Settings")
        assertNewestSyncSays("2 pages didn't arrive. About 3 seconds is held up, the first part missed in 1 sync. Everything else is saved on this iPhone.")
        app.attachScreenshot(to: self, named: "Two parts, Sync history")
    }

    /// "The pendant status, the top row on Recordings and Sync history" say the same, also about a page
    /// with an empty copy from an earlier sync, which no longer counts as one that didn't arrive.
    func testSyncHistorySaysItTooWhenAnUnprovenCopyIsSaved() {
        open("audioUnreadable")
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
        open("audioUnreadable,audioHeldUp")
        assertRecordingsSay("Some audio hasn't arrived", counting(1))
        assertSettingsSay("Some audio hasn't arrived", counting(1))
        let newest = assertNewestSyncSays("About 1 second is held up, missed in 1 sync. Everything else is saved on this iPhone.")
        XCTAssertTrue(newest.contains("Finished in"), newest)
        XCTAssertFalse(newest.contains("didn't arrive"), newest)
        app.attachScreenshot(to: self, named: "Held up with an empty copy, Sync history")
    }

    /// "The app says what is held up" is also right when the page comes once its sync is over and nobody
    /// syncs again: 11 pages of audio are then saved, not 10, and nothing counts as held up.
    func testSaysThatNothingIsHeldUpOnceAPageCameLate() {
        open("audioComesLate")
        assertRecordingsSay("Some audio didn't arrive", "Sync again to retry.")
        XCTAssertTrue(app.staticTexts[app.length(seconds: 16)].firstMatch.waitForExistence(timeout: 5), app.debugDescription)
        app.attachScreenshot(to: self, named: "Came late, Recordings")
        app.show("Settings")
        XCTAssertTrue(app.staticTexts["Some audio didn't arrive. Sync again to retry."].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Came late, Settings")
        let newest = assertNewestSyncSays("11 pages copied")
        XCTAssertFalse(newest.contains("held up"), newest)
        app.attachScreenshot(to: self, named: "Came late, Sync history")
    }

    /// "Red stays for storage above 80%", and Settings says both. The storage is known before the sync
    /// ends, and only its end says what is held up.
    func testANearlyFullPendantComesFirst() {
        open("audioHeldUp,storageFull")
        XCTAssertTrue(row("Pendant storage 100% full, It stops recording when it's full.").waitForExistence(timeout: 40))
        XCTAssertTrue(app.buttons["Sync now"].wait(for: \.isEnabled, toEqual: true, timeout: 40))
        XCTAssertTrue(row("Pendant storage 100% full, It stops recording when it's full.").exists)
        XCTAssertFalse(row("Some audio hasn't arrived, \(counting(1))").exists)
        app.attachScreenshot(to: self, named: "Held up and nearly full, Recordings")
        assertSettingsSay("Some audio hasn't arrived", counting(1))
        XCTAssertTrue(app.staticTexts["It stops recording when it's full."].exists)
        app.attachScreenshot(to: self, named: "Held up and nearly full, Settings")
    }

    /// "Part 1's longer lines have to wrap at large sizes too."
    func testTheWordsWrapAtTheLargestSize() {
        XCUIDevice.shared.appearance = .dark
        missTwice("audioHeldUp")
        open("audioHeldUp", and: ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"])
        let words = "About 1 second, missed in 3 syncs since \(march14). Everything else is saved on this iPhone. The pendant can't make room past it."
        assertRecordingsSay("The pendant isn't sending some audio", words)
        app.attachScreenshot(to: self, named: "Largest text, Recordings")
        app.show("Settings")
        let detail = text(words)
        XCTAssertTrue(detail.waitForExistence(timeout: 5))
        // One line at this size is about 60 points high.
        XCTAssertGreaterThan(detail.frame.height, 300)
        XCTAssertGreaterThanOrEqual(detail.frame.minX, app.frame.minX)
        XCTAssertLessThanOrEqual(detail.frame.maxX, app.frame.maxX)
        app.attachScreenshot(to: self, named: "Largest text, Settings")
        app.swipeUp()
        assertNewestSyncSays("1 page didn't arrive. About 1 second is held up, missed in 3 syncs. Everything else is saved on this iPhone.")
        app.attachScreenshot(to: self, named: "Largest text, Sync history")
    }

    // MARK: Steps

    /// Ends connected, on Recordings.
    private func open(_ trouble: String, and arguments: [String] = []) {
        app.terminate()
        app.launchArguments = ["-SavedIn", folder, "-PendantTrouble", trouble] + arguments
        app.launch()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: 5))
        app.connectPendant()
    }

    /// As the app writes it: "March 14" in the United States, "14 March" in the United Kingdom.
    private var march14: String {
        ISO8601DateFormatter().date(from: "2026-03-14T10:00:00Z")!.formatted(.dateTime.month(.wide).day())
    }

    /// On March 14: 10:00 in London is on the same day from Hawaii to New Zealand.
    private func missTwice(_ trouble: String) {
        open(trouble, and: ["-Now", "2026-03-14T10:00:00Z"])
        XCTAssertTrue(app.staticTexts["Some audio hasn't arrived"].firstMatch.waitForExistence(timeout: 40))
        app.buttons["Sync now"].tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'missed in 2 syncs'")).firstMatch.waitForExistence(timeout: 40))
    }

    private func counting(_ syncs: Int) -> String {
        "About 1 second, missed in \(syncs) sync\(syncs == 1 ? "" : "s"). The app keeps trying. Everything else is saved on this iPhone."
    }

    private func row(_ label: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label == %@", label)).firstMatch
    }

    /// `staticTexts[words]` refuses more than 128 characters.
    private func text(_ words: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label == %@", words)).firstMatch
    }

    private func assertRecordingsSay(_ title: String, _ detail: String, line: UInt = #line) {
        XCTAssertTrue(row("\(title), \(detail)").waitForExistence(timeout: 40), app.debugDescription, line: line)
        XCTAssertTrue(app.buttons["Sync now"].exists, line: line)
    }

    private func assertSettingsSay(_ title: String, _ detail: String, line: UInt = #line) {
        app.show("Settings")
        for words in [title, detail] { XCTAssertTrue(text(words).waitForExistence(timeout: 5), words, line: line) }
        XCTAssertFalse(app.staticTexts["Up to date"].exists, line: line)
    }

    /// Starts on Settings. Returns everything the newest sync says.
    @discardableResult private func assertNewestSyncSays(_ words: String, line: UInt = #line) -> String {
        app.buttons["Sync history"].tap()
        let newest = app.descendants(matching: .any).matching(identifier: "sync").firstMatch
        XCTAssertTrue(newest.waitForExistence(timeout: 5), line: line)
        XCTAssertTrue(newest.label.contains(words), newest.label, line: line)
        return newest.label
    }
}
