import XCTest

/// The intent is the first version's "Transcripts and search" and "Word timestamps, so you can tap a
/// word to hear it", in the states DESIGN.md names. The simulated pendant's recordings repeat the
/// speech the API's transcript example was made from, so its words are really there to hear.
@MainActor
final class TranscriptUITests: XCTestCase {
    private let app = XCUIApplication()
    /// 15 repeats of the speech, and 3.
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

    func testReadsTapsAWordAndSearches() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        connect(to: server)

        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:00")
        app.attachScreenshot(to: self, named: "Transcript")

        // "dentist," starts at 8.68 seconds, and its line at 4.68.
        let word = try app.coordinate(ofWord: "dentist")
        let tapped = Date.now
        word.tap()
        let heard = try app.seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThanOrEqual(Double(heard), 8.68 + Date.now.timeIntervalSince(tapped))
        app.attachScreenshot(to: self, named: "Playing from a word")

        // The mark moves on at 9.8 seconds. The next line lasts 1.4 seconds, which a slow computer can spend
        // between two looks at the screen, so the mark may already be on any line after the tapped one.
        await fulfillment(of: [expectation(for: NSPredicate(format: "isSelected == false"), evaluatedWith: line("when no real device"))], timeout: 10)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "isSelected == true")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(line("Hello from the simulated pendant").isSelected)
        app.buttons["Pause"].tap()

        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked) }
        app.goBack()
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search")
        field.tap()
        field.typeText("dentist")
        let result = app.buttons.matching(NSPredicate(format: "label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        XCTAssertTrue(result.label.contains("At 0:08"), result.label)
        app.attachScreenshot(to: self, named: "Search results")
        result.tap()
        XCTAssertTrue(line("when no real device").waitForExistence(timeout: 5))
        XCTAssertEqual(elapsed.label, "0:08")
        XCTAssertTrue(line("when no real device").isSelected)
        app.attachScreenshot(to: self, named: "Opened from search")

        // One server's words and results don't stay when another takes its place.
        let other = try await StandInServer(id: "s2")
        // Unlike the app's own `open`, the system's leaves the recording on the screen.
        XCUIDevice.shared.system.open(pairingLink(to: other))
        acceptPairingLink()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertFalse(line("when no real device").exists)
        // Neither does the recording close when that one stops accepting this iPhone. The transcript asks
        // again every 5 seconds. Leaving the app to hurry it can lose the tap on Back below, which then
        // lands while the app is still opening.
        other.revoke()
        XCTAssertTrue(app.staticTexts["Can't get the transcript"].waitForExistence(timeout: 15))
        app.goBack()
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(result.exists)
    }

    /// ROADMAP.md, "Ask your recordings, with links to the exact moment".
    func testAnswersAQuestionAndPlaysTheMomentItCameFrom() async throws {
        let server = try await StandInServer()
        server.answer("GET /v1/transcript", Examples.transcript)
        connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        let recording = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        app.goBack()

        let question = "What did I want to do about my teeth?"
        server.answer("GET /v1/search") { Examples.search($0, found: recording, example: "search-by-meaning", for: question) }
        server.answer("POST /v1/ask") { _ in .json("424 Failed Dependency", Examples.data("error-model-away")) }
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(question)
        let ask = app.buttons["Ask “\(question)”"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["1 recording"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Search with a question")
        ask.tap()

        XCTAssertTrue(app.staticTexts["Can't answer"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["The language model is off or too busy. Check that it is running, then ask again."].exists)
        app.attachScreenshot(to: self, named: "Model is off")

        server.answer("POST /v1/ask") { _ in .json("200 OK", Examples.data("ask-nothing-found")) }
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["No answer found"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "No answer found")
        app.goBack()

        server.answer("POST /v1/ask") { .json("200 OK", Examples.answer(to: $0, from: recording)) }
        server.hold("POST /v1/ask")
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        ask.tap()
        XCTAssertTrue(app.staticTexts["Looking through your transcripts"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Asking")
        // The answer also comes while another screen is open.
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        server.release()
        await fulfillment(of: [expectation(for: NSPredicate { _, _ in server.asked == 3 }, evaluatedWith: nil)], timeout: 5)
        app.show("Search")
        XCTAssertTrue(app.staticTexts["You wanted to call the dentist."].waitForExistence(timeout: 5))
        let moment = app.buttons.matching(NSPredicate(format: "label CONTAINS 'At 0:08' AND label CONTAINS 'call the dentist'")).firstMatch
        XCTAssertTrue(moment.exists)
        app.attachScreenshot(to: self, named: "Answer")

        // "call the dentist" starts at 8.28 seconds, and plays without another press.
        moment.tap()
        XCTAssertTrue(app.buttons["Pause"].waitForExistence(timeout: 5))
        app.buttons["Pause"].tap()
        let heard = try app.seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThan(heard, 30)
        app.attachScreenshot(to: self, named: "Playing from an answer")
        app.goBack()
        XCTAssertTrue(app.staticTexts["You wanted to call the dentist."].waitForExistence(timeout: 5))
        XCTAssertEqual(server.asked, 3)
    }

    func testSaysWhyThereIsNoTranscriptAndKeepsTheOnesItHas() async throws {
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Transcript not ready"].exists)
        app.attachScreenshot(to: self, named: "Recording without a server")
        app.goBack()

        let server = try await StandInServer()
        connect(to: server)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Transcript not ready"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Play"].isEnabled)
        app.attachScreenshot(to: self, named: "Transcript not ready")

        // It appears without leaving the screen.
        server.answer("GET /v1/transcript", Examples.transcript)
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 10))
        app.goBack()

        server.stop()
        app.terminate()
        app.launch()
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(line("Hello from the simulated pendant").waitForExistence(timeout: 5))
        app.goBack()
        app.staticTexts[short].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Server not reachable"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Server not reachable")
        app.goBack()

        app.forgetServer()
        app.goBack()
        app.show("Recordings")
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
        app.show("Search")
        XCTAssertTrue(app.staticTexts["Search needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.searchFields.firstMatch.exists)
    }

    private var elapsed: XCUIElement { app.staticTexts["elapsed"] }

    /// The first line that starts with these words.
    private func line(_ start: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", start)).firstMatch
    }

    private func connect(to server: StandInServer) {
        app.open(pairingLink(to: server))
        acceptPairingLink()
        app.show("Settings")
        let row = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'Home recorder'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        app.show("Recordings")
    }

    private func pairingLink(to server: StandInServer) -> URL {
        let address = server.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!
        return URL(string: "wordfob://pair?server=\(address)&code=\(StandInServer.code)")!
    }

    private func acceptPairingLink() {
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 5))
        app.buttons["Connect to server"].firstMatch.tap()
    }
}

private extension StandInServer {
    /// How often it was asked a question.
    var asked: Int { requests.count { $0 == "POST /v1/ask" } }
}

/// The API description's own examples, made to fit the simulated pendant's recordings.
enum Examples {
    /// The words of the speech, once for each time it is repeated in the long recording.
    @Sendable static func transcript(for query: [String: String]) -> Data? {
        var answer = example("transcript")
        answer["recording"] = recording(answer["recording"], for: query)
        var transcript = answer["transcript"] as! [String: Any]
        let segments = transcript["segments"] as! [[String: Any]]
        transcript["segments"] = (0..<15).flatMap { round in
            segments.map { segment in
                var segment = moved(segment, by: round * 11740, ["start_ms", "end_ms"])
                segment["words"] = (segment["words"] as! [[String: Any]]).map { moved($0, by: round * 11740, ["s", "e"]) }
                return segment
            }
        }
        answer["transcript"] = transcript
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// The example's answer to its question, and none to any other.
    /// - Parameter transcriptRequest: the app's request for the transcript of the recording to answer from.
    static func answer(to request: Request, from transcriptRequest: String) -> Data {
        var answer = example("ask")
        guard request.json["question"] as? String == answer["question"] as? String else { return data("ask-nothing-found") }
        var claims = answer["claims"] as! [[String: Any]]
        var citations = claims[0]["citations"] as! [[String: Any]]
        citations[0]["recording"] = recording(citations[0]["recording"], for: query(of: transcriptRequest))
        claims[0]["citations"] = citations
        answer["claims"] = claims
        return try! JSONSerialization.data(withJSONObject: answer)
    }

    /// - Parameters:
    ///   - request: the app's request for the transcript of the recording to find.
    ///   - words: what finds it, instead of the example's own query. Nothing else does.
    static func search(_ query: [String: String], found request: String, example name: String = "search", for words: String? = nil) -> Data? {
        var answer = example(name)
        var results = answer["results"] as! [[String: Any]]
        results[0]["recording"] = recording(results[0]["recording"], for: self.query(of: request))
        answer["results"] = query["q"] == words ?? answer["query"] as? String ? results : []
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    private static func query(of request: String) -> [String: String] {
        let items = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
        return Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value ?? "") })
    }

    private static func recording(_ example: Any?, for query: [String: String]) -> [String: Any] {
        var recording = example as! [String: Any]
        recording["pendant_id"] = query["pendant_id"]
        recording["storage_instance"] = query["storage_instance"]
        recording["first_page"] = Int(query["first_page"] ?? "")
        // Past the end of every simulated recording, so none of it is missing.
        recording["last_page"] = 100_000
        recording["duration_ms"] = 15 * 11740
        return recording
    }

    private static func moved(_ times: [String: Any], by offset: Int, _ names: [String]) -> [String: Any] {
        names.reduce(into: times) { $0[$1] = ($0[$1] as! Int) + offset }
    }

    static func data(_ name: String) -> Data {
        try! Data(contentsOf: Bundle(for: TranscriptUITests.self).url(forResource: name, withExtension: "json")!)
    }

    private static func example(_ name: String) -> [String: Any] {
        try! JSONSerialization.jsonObject(with: data(name)) as! [String: Any]
    }
}
