import Vision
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
        if !app.staticTexts[long].firstMatch.waitForExistence(timeout: 2) {
            app.buttons["Connect pendant"].tap()
            XCTAssertTrue(app.staticTexts["Up to date"].waitForExistence(timeout: 40))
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
        let word = try coordinate(ofWord: "dentist")
        let tapped = Date.now
        word.tap()
        let heard = try seconds(elapsed.label)
        XCTAssertGreaterThanOrEqual(heard, 8)
        XCTAssertLessThanOrEqual(Double(heard), 8.68 + Date.now.timeIntervalSince(tapped))
        app.attachScreenshot(to: self, named: "Playing from a word")

        // The mark moves on to the next line, which starts at 9.8 seconds.
        await fulfillment(of: [expectation(for: NSPredicate(format: "isSelected == true"), evaluatedWith: line("the project notes"))], timeout: 10)
        app.buttons["Pause"].tap()

        let asked = try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") })
        server.answer("GET /v1/search") { Examples.search($0, found: asked) }
        app.goBack()
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Home with search")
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
        app.goBack()
        XCTAssertTrue(app.buttons["Connect pendant"].waitForExistence(timeout: 5))
        XCTAssertFalse(result.exists)
    }

    func testSaysWhyThereIsNoTranscriptAndKeepsTheOnesItHas() async throws {
        XCTAssertFalse(app.searchFields.firstMatch.exists)
        app.staticTexts[long].firstMatch.tap()
        XCTAssertTrue(elapsed.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Transcript not ready"].exists)
        app.attachScreenshot(to: self, named: "Recording without a server")
        app.goBack()

        let server = try await StandInServer()
        connect(to: server)
        XCTAssertTrue(app.searchFields["Search recordings"].waitForExistence(timeout: 5))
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
        XCTAssertTrue(app.staticTexts[long].firstMatch.waitForExistence(timeout: 5))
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
        let row = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'Home recorder'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
    }

    private func pairingLink(to server: StandInServer) -> URL {
        let address = server.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!
        return URL(string: "openlimitless://pair?server=\(address)&code=\(StandInServer.code)")!
    }

    private func acceptPairingLink() {
        XCTAssertTrue(app.navigationBars["Pairing link"].waitForExistence(timeout: 5))
        app.buttons["Connect to server"].firstMatch.tap()
    }

    private func seconds(_ clock: String) throws -> Int {
        try clock.split(separator: ":").map { try XCTUnwrap(Int($0)) }.reduce(0) { $0 * 60 + $1 }
    }

    /// Finds a word in the picture of the screen. A line is one element to the accessibility tree,
    /// as VoiceOver needs it, so the tree can't say where a word is.
    private func coordinate(ofWord word: String) throws -> XCUICoordinate {
        let picture = try XCTUnwrap(app.screenshot().image.cgImage)
        let request = VNRecognizeTextRequest()
        try VNImageRequestHandler(cgImage: picture).perform([request])
        for text in request.results?.compactMap({ $0.topCandidates(1).first }) ?? [] {
            guard let range = text.string.range(of: word), let box = try text.boundingBox(for: range)?.boundingBox else { continue }
            return app.coordinate(withNormalizedOffset: CGVector(dx: box.midX, dy: 1 - box.midY))
        }
        throw NotOnScreen(word: word)
    }

    private struct NotOnScreen: Error { let word: String }
}

/// The API description's own examples, made to fit the simulated pendant's recordings.
private enum Examples {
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

    /// - Parameter request: the app's request for the transcript of the recording to find.
    static func search(_ query: [String: String], found request: String) -> Data? {
        let asked = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
        var answer = example("search")
        var results = answer["results"] as! [[String: Any]]
        results[0]["recording"] = recording(
            results[0]["recording"], for: Dictionary(uniqueKeysWithValues: asked.map { ($0.name, $0.value ?? "") })
        )
        answer["results"] = query["q"] == answer["query"] as? String ? results : []
        return try? JSONSerialization.data(withJSONObject: answer)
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

    private static func example(_ name: String) -> [String: Any] {
        let url = Bundle(for: TranscriptUITests.self).url(forResource: name, withExtension: "json")!
        return try! JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [String: Any]
    }
}
