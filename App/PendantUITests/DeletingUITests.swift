import SQLite3
import XCTest

/// The intent is the owner's answers on deleting: from the iPhone, with or without a server, hidden at
/// once, 30 days to put it back or Delete now, and the app says who it waits for.
@MainActor
final class DeletingUITests: XCTestCase {
    private let app = XCUIApplication()
    private let store = UUID()
    /// The server that another phone uses too. It answers for as long as somebody holds it.
    private var elsewhere: (server: StandInServer, deletions: StandInDeletions)?
    private var long: String { SimulatedRecording.long.length(in: app) }
    private var short: String { SimulatedRecording.short.length(in: app) }
    private var oldest: String { SimulatedRecording.oldest.length(in: app) }

    override func setUp() async throws {
        continueAfterFailure = false
        app.launchArguments = ["-NothingSaved", "-EmptyStoreID", store.uuidString]
    }

    override func tearDown() async throws {
        XCUIDevice.shared.appearance = .light
        // XCTest keeps every test until the last one ends. The app stays connected and its simulated pendant
        // is always the same one, so the next test would follow what this one deleted.
        elsewhere = nil
    }

    func testADeletedRecordingStaysHiddenAndCanBePutBack() throws {
        openWithoutServer()
        app.staticTexts[long].tap()
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "An open recording")
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["Delete this recording?"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts[
            "It's erased from this iPhone after 30 days. Until then you can put it back, under Recently deleted in Settings."
        ].exists)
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
        app.staticTexts[long].tap()
        expectToHearIt()
    }

    /// Hidden at once everywhere: titles, recaps, search and answers too. The server goes on answering as if it
    /// had heard of nothing, as one that is behind does.
    func testADeletedRecordingLeavesTitlesRecapsSearchAndAnswers() async throws {
        openWithoutServer()
        let server = try await StandInServer()
        let pages = StandInPages(on: server), deletions = StandInDeletions(on: server)
        server.answer("GET /v1/transcript", Examples.transcript)
        connect(to: server)
        app.show("Recordings")
        app.staticTexts[oldest].tap()
        XCTAssertTrue(words.waitForExistence(timeout: 10))
        let otherTitle = app.pageTitle
        app.goBack()
        app.staticTexts[long].tap()
        XCTAssertTrue(words.waitForExistence(timeout: 10))
        let title = app.pageTitle
        app.goBack()
        let two = Examples.AboutTwo(
            request: try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") }),
            first: SimulatedRecording.long.pages, second: SimulatedRecording.oldest.pages
        )
        let question = "What did I want to do about my teeth?"
        server.answer("GET /v1/recordings") { (_: [String: String]) in two.recordings() }
        server.answer("GET /v1/recaps") { (_: [String: String]) in two.recaps() }
        server.answer("GET /v1/search") { two.search($0, for: question) }
        server.answer("POST /v1/ask") { _ in .json("200 OK", two.answer()) }

        func expectEverything(_ isThere: Bool, _ when: String) {
            app.show("Recordings")
            XCTAssertTrue(app.staticTexts[Examples.AboutTwo.titles[1]].waitForExistence(timeout: 10), when)
            for element in [recap, app.staticTexts[Examples.AboutTwo.titles[0]], app.staticTexts[long]] {
                XCTAssertTrue(isThere ? element.waitForExistence(timeout: 10) : !element.exists, "\(element) \(when)")
            }
            XCTAssertTrue(app.staticTexts[oldest].exists, when)
            app.attachScreenshot(to: self, named: "Recordings \(when)")
        }
        func expectResults(_ isThere: Bool, _ when: String) {
            XCTAssertTrue(app.staticTexts[isThere ? "2 recordings" : "1 recording"].waitForExistence(timeout: 10), when)
            XCTAssertEqual(result(from: title).exists, isThere, when)
            XCTAssertTrue(result(from: otherTitle).exists, when)
            app.attachScreenshot(to: self, named: "Search \(when)")
        }
        func expectClaims(_ isThere: Bool, _ when: String) {
            XCTAssertTrue(app.staticTexts[Examples.AboutTwo.claims[1]].waitForExistence(timeout: 10), when)
            XCTAssertEqual(app.staticTexts[Examples.AboutTwo.claims[0]].exists, isThere, when)
            app.attachScreenshot(to: self, named: "Answer \(when)")
        }
        let ask = app.buttons["Ask “\(question)”"]

        // The app asks for titles and recaps again when it comes to the front.
        XCUIDevice.shared.press(.home)
        app.activate()
        expectEverything(true, "before")
        search(for: question)
        expectResults(true, "before")
        ask.tap()
        expectClaims(true, "before")

        // The answer stays open meanwhile.
        app.show("Recordings")
        app.staticTexts[long].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        app.buttons["Delete"].tap()
        confirm("Delete")
        XCTAssertTrue(app.staticTexts[oldest].waitForExistence(timeout: 5))
        expectEverything(false, "after")
        app.show("Search")
        expectClaims(false, "after")
        app.goBack()
        expectResults(false, "after")

        app.terminate()
        app.launch()
        expectEverything(false, "after a restart")
        search(for: question)
        expectResults(false, "after a restart")
        ask.tap()
        expectClaims(false, "after a restart")

        openRecentlyDeleted()
        button("Put back").tap()
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 10))
        expectEverything(true, "put back")
        app.show("Search")
        expectClaims(true, "put back")
        app.show("Recordings")
        app.staticTexts[long].tap()
        XCTAssertTrue(words.waitForExistence(timeout: 10))
        expectToHearIt()
        wait(for: "the server to hear that it was put back") { deletions.statuses == ["undone"] }
        XCTAssertGreaterThan(pages.stored.count, 0)
    }

    /// The approved 30 days end while the list is open.
    func testARecordingWhoseTimeIsOverLeavesTheOpenList() throws {
        openWithoutServer()
        delete([short, oldest])
        openRecentlyDeleted()
        for length in [short, oldest] { XCTAssertTrue(row(of: length).waitForExistence(timeout: 5), length) }

        // The list still offers it, as in the moment before it notices.
        try change("UPDATE deletion SET erase_after_ms = 0 WHERE first_page = \(SimulatedRecording.short.pages.lowerBound)")
        button("Put back").tap()
        let alert = app.alerts["Too late to put it back"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Too late")
        alert.buttons["Close"].tap()
        XCTAssertTrue(row(of: short).waitForNonExistence(timeout: 5))
        XCTAssertTrue(row(of: oldest).exists)

        app.goBack()
        let end = Int(Date.now.timeIntervalSince1970 * 1000) + 10_000
        try change("UPDATE deletion SET erase_after_ms = \(end) WHERE first_page = \(SimulatedRecording.oldest.pages.lowerBound)")
        app.buttons["Recently deleted"].tap()
        XCTAssertTrue(row(of: oldest).waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 20))
        XCTAssertFalse(row(of: oldest).exists)
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: 5))
        for length in [short, oldest] { XCTAssertFalse(app.staticTexts[length].exists, length) }
    }

    /// Its pages stay, hidden, until the pendant has shown that it holds none of them.
    func testDeletesSeveralAndErasesOneOfThemNow() throws {
        openWithoutServer()
        XCTAssertEqual(try savedPages(), Array(SimulatedRecording.pages))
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
        XCTAssertEqual(try savedPages(), Array(SimulatedRecording.pages))
        app.attachScreenshot(to: self, named: "Waiting for the pendant")

        // The next sync hears that the copy is gone.
        app.goBack()
        app.syncAgain()
        let deadline = Date.now + 20
        while try savedPages().count == SimulatedRecording.pages.count, .now < deadline { usleep(100_000) }
        XCTAssertEqual(try savedPages(), SimulatedRecording.pages.filter { !SimulatedRecording.short.pages.contains($0) })
        app.bringIntoView(app.buttons["Recently deleted"])
        app.buttons["Recently deleted"].tap()
        XCTAssertTrue(row(of: oldest).waitForExistence(timeout: 5))
        XCTAssertFalse(waitingLine("Waiting for your pendant").exists)
    }

    /// The words in the question are what someone agrees to. Meanwhile the recording can grow, as when a part
    /// that another phone deleted is put back, or a sync brings the pages between two recordings.
    func testDeletesOnlyWhatWasThereWhenItWasPicked() async throws {
        try await openWithoutTheMiddle()
        try pickThePart()
        try expectTheMiddleToComeBack()
        app.attachScreenshot(to: self, named: "Grown after it was picked")
        app.buttons["Delete"].tap()
        confirm("Delete")
        try expectOnlyThePartIsDeleted()
    }

    /// The question also stays open while the list behind it changes, so that it can be read during a sync.
    func testDeletesOnlyWhatWasThereWhenItWasAsked() async throws {
        try await openWithoutTheMiddle()
        try pickThePart()
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["Delete this recording?"].waitForExistence(timeout: 5))
        try expectTheMiddleToComeBack()
        app.attachScreenshot(to: self, named: "Grown while asking")
        confirm("Delete")
        try expectOnlyThePartIsDeleted()
    }

    func testDeletesOnlyWhatWasThereWhenAPageAsked() async throws {
        try await openWithoutTheMiddle()
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        app.bringIntoView(app.buttons["Select recordings"])
        try pickThePart()
        app.buttons["Delete"].tap()
        let asked = app.scrollViews.containing(.staticText, identifier: "Delete this recording?").firstMatch
        XCTAssertTrue(asked.waitForExistence(timeout: 5))
        try expectTheMiddleToComeBack()
        let delete = asked.buttons["Delete"]
        app.bringIntoView(delete)
        app.attachScreenshot(to: self, named: "Grown while a page asks")
        delete.tap()
        try expectOnlyThePartIsDeleted()
    }

    /// As when another phone deletes something while someone here reads what Delete now does.
    func testAsksOnWhileTheListOfDeletedRecordingsGrows() async throws {
        openWithoutServer()
        try await connectWhereAnotherPhoneDeleted(SimulatedRecording.long.pages)
        openRecentlyDeleted()
        XCTAssertTrue(row(of: long).waitForExistence(timeout: 20))
        button("Delete now").tap()
        XCTAssertTrue(app.staticTexts["Delete this recording now?"].waitForExistence(timeout: 5))
        try deleteElsewhere(SimulatedRecording.short.pages)
        XCTAssertTrue(row(of: short).waitForExistence(timeout: Self.untilTheAppAsksAgain))
        app.attachScreenshot(to: self, named: "More deleted while asking")
        confirm("Delete now")
        XCTAssertTrue(row(of: long).waitForNonExistence(timeout: 10))
        XCTAssertTrue(row(of: short).exists)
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
        XCTAssertTrue(app.staticTexts[
            "It's erased from this iPhone and your server after 30 days. Until then you can put it back, under Recently deleted in Settings."
        ].waitForExistence(timeout: 5))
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

    /// "Hidden at once" also holds for what lies over the recording's page.
    func testClosesTheQuestionWhoSpeaksWhenTheRecordingIsDeletedElsewhere() async throws {
        openWithoutServer()
        let server = try await StandInServer()
        elsewhere = (server, StandInDeletions(on: server))
        let people = StandInPeople(on: server)
        connect(to: server)
        app.show("Recordings")
        app.staticTexts[short].tap()
        let speaker = app.scrollViews.buttons["Speaker 1"].firstMatch
        XCTAssertTrue(speaker.waitForExistence(timeout: 20))
        speaker.tap()
        let question = app.navigationBars["Who is this?"]
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        try deleteElsewhere(SimulatedRecording.short.pages)
        XCTAssertTrue(question.waitForNonExistence(timeout: Self.untilTheAppAsksAgain))
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[short].exists)
        XCTAssertEqual(people.known.names, [])
    }

    /// The server has the recording's end from another iPhone, so only the words here are about what was deleted.
    func testClosesTheQuestionWhoSpeaksWhenOnlyAnEndThatIsNotHereIsDeleted() async throws {
        openWithoutServer()
        let server = try await StandInServer()
        elsewhere = (server, StandInDeletions(on: server))
        let people = StandInPeople(on: server)
        connect(to: server)
        app.show("Recordings")
        app.staticTexts[short].tap()
        let speaker = app.scrollViews.buttons["Speaker 1"].firstMatch
        XCTAssertTrue(speaker.waitForExistence(timeout: 20))
        speaker.tap()
        let question = app.navigationBars["Who is this?"]
        XCTAssertTrue(question.waitForExistence(timeout: 5))
        try deleteElsewhere(Examples.lastPage...Examples.lastPage)
        XCTAssertTrue(question.waitForNonExistence(timeout: Self.untilTheAppAsksAgain))
        // The recording itself stays open.
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        XCTAssertFalse(speaker.exists)
        XCTAssertEqual(people.known.names, [])
    }

    /// What is open to be corrected can be words of the part that was deleted.
    func testClosesACorrectionWhenOnlyAnEndThatIsNotHereIsDeleted() async throws {
        openWithoutServer()
        let server = try await StandInServer()
        elsewhere = (server, StandInDeletions(on: server))
        let corrections = StandInCorrections(on: server)
        connect(to: server)
        app.show("Recordings")
        app.staticTexts[long].tap()
        let words = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Hello from the stimulated pendant'")).firstMatch
        XCTAssertTrue(words.waitForExistence(timeout: 20))
        app.startCorrecting()
        try app.coordinate(ofWord: "stimulated").tap()
        let save = app.buttons["Save words"]
        XCTAssertTrue(save.waitForExistence(timeout: 5))
        try deleteElsewhere(Examples.lastPage...Examples.lastPage)
        XCTAssertTrue(save.waitForNonExistence(timeout: Self.untilTheAppAsksAgain))
        // The recording itself stays open, with nothing left to correct.
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 5))
        XCTAssertFalse(words.exists)
        XCTAssertFalse(app.buttons["Done"].exists)
        XCTAssertTrue(corrections.isUnchanged)
    }

    /// The samples' plan: every feature works there, and they never mix with the person's own recordings.
    func testASampleAndARecordingAreDeletedApartFromEachOther() async throws {
        openWithoutServer()
        let before = try savedPages()
        let server = try await StandInServer()
        let deletions = StandInDeletions(on: server)
        connect(to: server)
        app.show("Recordings")
        delete([short])
        wait(for: "the server to hear of it") { deletions.statuses == ["waiting"] }

        app.show("Settings")
        let samples = app.buttons["Try sample recordings"], sample = app.length(seconds: 19), other = app.length(seconds: 12)
        app.bringIntoView(samples)
        samples.tap()
        XCTAssertTrue(app.staticTexts[sample].waitForExistence(timeout: 20))
        openRecentlyDeleted()
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 5))
        // The menu keeps each screen where it was left, and this page is opened from the start again below.
        app.goBack()
        app.show("Recordings")
        app.staticTexts[sample].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 20))
        app.buttons["Delete"].tap()
        // The samples have no server, though the person has one.
        XCTAssertTrue(app.staticTexts[
            "It's erased from this iPhone after 30 days. Until then you can put it back, under Recently deleted in Settings."
        ].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking about a sample")
        confirm("Delete")
        XCTAssertTrue(app.staticTexts[other].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts[sample].waitForNonExistence(timeout: 10))
        openRecentlyDeleted()
        XCTAssertTrue(row(of: sample).waitForExistence(timeout: 5))
        XCTAssertFalse(waitingLine("Waiting for your server").exists)
        app.attachScreenshot(to: self, named: "Recently deleted samples")
        button("Delete now").tap()
        confirm("Delete now")
        XCTAssertTrue(app.staticTexts["Nothing to put back"].waitForExistence(timeout: 10))

        app.buttons["Leave samples"].tap()
        XCTAssertTrue(app.buttons["Leave samples"].waitForNonExistence(timeout: 10))
        openRecentlyDeleted()
        XCTAssertTrue(row(of: short).waitForExistence(timeout: 5))
        XCTAssertFalse(row(of: sample).exists)
        XCTAssertEqual(try savedPages(), before)
        XCTAssertEqual(try numbers("SELECT first_page FROM deletion"), [SimulatedRecording.short.pages.lowerBound])
        button("Put back").tap()
        wait(for: "the server to hear of it") { deletions.statuses == ["undone"] }
        app.show("Recordings")
        for length in [short, long] { XCTAssertTrue(app.staticTexts[length].waitForExistence(timeout: 5), length) }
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

    func testReadsWellAtTheLargestText() {
        openWithoutServer()
        app.terminate()
        app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        app.bringIntoView(app.staticTexts[short])
        app.staticTexts[short].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        app.buttons["Delete"].tap()
        // iOS's own question cuts its words off at this size, so a page asks, and its button is below them.
        let asked = app.scrollViews.containing(.staticText, identifier: "Delete this recording?").firstMatch
        let words = asked.staticTexts[
            "It's erased from this iPhone after 30 days. Until then you can put it back, under Recently deleted in Settings."
        ]
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking, largest text")
        let delete = asked.buttons["Delete"]
        XCTAssertGreaterThanOrEqual(delete.frame.minY, words.frame.maxY)
        app.bringIntoView(delete)
        XCTAssertTrue(delete.isHittable)
        app.attachScreenshot(to: self, named: "Asking, largest text, its end")
        app.buttons["Cancel"].tap()
        XCTAssertTrue(words.waitForNonExistence(timeout: 5))
        app.buttons["Delete"].tap()
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        app.bringIntoView(delete)
        delete.tap()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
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

    private static let middle = 290...320
    private static let part = SimulatedRecording.long.pages.lowerBound...middle.lowerBound - 1

    /// The stand-in server keeps no pages, so the app asks it again and again, each time after a longer pause.
    private static let untilTheAppAsksAgain: TimeInterval = 90

    /// Ends on Recordings, with one on each side of what another phone deleted from the long one.
    private func openWithoutTheMiddle() async throws {
        openWithoutServer()
        try await connectWhereAnotherPhoneDeleted(Self.middle)
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[try lengthOfThePart()].waitForExistence(timeout: 20))
    }

    private func connectWhereAnotherPhoneDeleted(_ pages: ClosedRange<Int>) async throws {
        let server = try await StandInServer()
        elsewhere = (server, StandInDeletions(on: server))
        try deleteElsewhere(pages)
        connect(to: server)
    }

    private func deleteElsewhere(_ pages: ClosedRange<Int>) throws {
        elsewhere?.deletions.delete(pages, pendant: try savedKey("device_id", of: "page"), storage: try savedKey("storage_instance", of: "page"))
    }

    private func expectTheMiddleToComeBack() throws {
        elsewhere?.deletions.putBackEverything()
        XCTAssertTrue(app.staticTexts[long].waitForExistence(timeout: Self.untilTheAppAsksAgain))
        XCTAssertFalse(app.staticTexts[try lengthOfThePart()].exists)
    }

    private func pickThePart() throws {
        let part = app.staticTexts[try lengthOfThePart()]
        app.buttons["Select recordings"].tap()
        app.bringIntoView(part)
        part.tap()
        XCTAssertTrue(app.buttons["Delete"].wait(for: \.isEnabled, toEqual: true, timeout: 5))
    }

    private func lengthOfThePart() throws -> String {
        let packets = try numbers("SELECT sum(packet_count) FROM page WHERE page_index BETWEEN \(Self.part.lowerBound) AND \(Self.part.upperBound)")
        return app.length(seconds: Int((Double(packets[0]) * 0.02).rounded()))
    }

    private func expectOnlyThePartIsDeleted() throws {
        XCTAssertTrue(app.staticTexts[long].waitForNonExistence(timeout: 10))
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
        XCTAssertEqual(try numbers("SELECT first_page FROM deletion WHERE undone_at_ms IS NULL"), [Self.part.lowerBound])
        XCTAssertEqual(try numbers("SELECT last_page FROM deletion WHERE undone_at_ms IS NULL"), [Self.part.upperBound])
        XCTAssertEqual(try numbers("SELECT count(*) FROM page"), [SimulatedRecording.pages.count])
    }

    private func connect(to server: StandInServer) {
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
    }

    /// Selects these on the list, and deletes them.
    private func delete(_ lengths: [String]) {
        app.buttons["Select recordings"].tap()
        XCTAssertTrue(app.buttons["Delete"].waitForExistence(timeout: 5))
        for length in lengths { app.staticTexts[length].tap() }
        app.buttons["Delete"].tap()
        confirm("Delete")
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 5))
    }

    private func search(for question: String) {
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(question)
    }

    /// Plays the open recording for a moment.
    private func expectToHearIt() {
        XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 10))
        app.buttons["Play"].tap()
        let elapsed = app.staticTexts["elapsed"]
        let moved = expectation(for: NSPredicate(format: "label >= '0:02'"), evaluatedWith: elapsed)
        wait(for: [moved], timeout: 15)
        app.buttons["Pause"].tap()
    }

    /// The first words of every recording.
    private var words: XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Hello from the simulated pendant'")).firstMatch
    }

    private var recap: XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'You made one short test recording'")).firstMatch
    }

    /// What search found in the recording whose page has this title, which is its time.
    private func result(from title: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label CONTAINS %@ AND label CONTAINS 'dentist'", title)).firstMatch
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

    private func linkToTheDeletedRecording() throws -> URL {
        let key = try ["device_id", "storage_instance", "first_page"].map { try savedKey($0, of: "deletion") }
        return URL(string: "wordfob://recording/\(key[0])/\(key[1])/\(key[2])/1000/")!
    }

    private func savedKey(_ column: String, of table: String) throws -> String {
        // SQLite has no unsigned numbers.
        String(UInt64(bitPattern: Int64(try XCTUnwrap(numbers("SELECT \(column) FROM \(table)").first))))
    }

    private func numbers(_ query: String) throws -> [Int] {
        try withPages { db in
            var statement: OpaquePointer?
            defer { sqlite3_finalize(statement) }
            XCTAssertEqual(sqlite3_prepare_v2(db, query, -1, &statement, nil), SQLITE_OK, query)
            var numbers: [Int] = []
            var step = sqlite3_step(statement)
            while step == SQLITE_ROW {
                numbers.append(Int(sqlite3_column_int64(statement, 0)))
                step = sqlite3_step(statement)
            }
            XCTAssertEqual(step, SQLITE_DONE, query)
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
