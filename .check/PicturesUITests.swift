import XCTest

/// Pictures for the pull request, not part of it.
@MainActor
final class PicturesUITests: XCTestCase {
    private let app = XCUIApplication()

    private func take(_ name: String) async throws {
        try await Task.sleep(for: .seconds(1))
        app.attachScreenshot(to: self, named: name)
    }

    private func reach(_ element: XCUIElement) {
        _ = element.waitForExistence(timeout: 5)
        for _ in 0..<12 where !(element.exists && element.isHittable) { app.swipeUp(velocity: .slow) }
    }

    private func top() { for _ in 1...5 { app.swipeDown(velocity: .fast) } }

    func testPictures() async throws {
        if ProcessInfo.processInfo.environment["LARGEST"] != nil {
            app.launchArguments = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        }
        // Set up at the usual size, where every step is on the screen.
        let arguments = app.launchArguments
        app.launchArguments = []
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        app.show("Recordings")
        let server = try await StandInServer()
        let pages = StandInPages(on: server)
        server.answer("GET /v1/transcript") { Examples.transcript(for: $0, summary: .ready) }
        app.connect(to: server)
        var asked: [String] = []
        for length in ["2 min, 56 sec", "35 sec", "1 min, 46 sec"] {
            reach(app.staticTexts[length].firstMatch)
            app.staticTexts[length].firstMatch.tap()
            XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 10))
            try await Task.sleep(for: .seconds(3))
            asked.append(try XCTUnwrap(server.requests.last { $0.contains("/v1/transcript?") }))
            app.goBack()
            top()
        }
        XCTAssertEqual(Set(asked).count, 3)
        XCTAssertFalse(pages.stored.isEmpty)
        let now = Date.now, keys = asked
        server.answer("GET /v1/recordings") { (_: [String: String]) in Pictured.recordings(keys, now) }
        server.answer("GET /v1/recaps") { (_: [String: String]) in Pictured.recaps(keys, now) }
        app.terminate()
        app.launchArguments = arguments
        app.launch()
        try await Task.sleep(for: .seconds(4))
        try await take("1 list")
        app.swipeUp(velocity: .slow)
        try await take("2 list, further down")
        top()
        let folded = app.staticTexts["3 action items"]
        if folded.waitForExistence(timeout: 2) {
            reach(folded)
            folded.tap()
            try await take("3 action items")
            app.swipeUp(velocity: .slow)
            try await take("4 action items, further down")
            folded.exists ? () : top()
            top()
        }
        reach(app.staticTexts["2 min, 56 sec"].firstMatch)
        app.staticTexts["2 min, 56 sec"].firstMatch.tap()
        try await Task.sleep(for: .seconds(3))
        try await take("5 recording")
        for part in 6...8 {
            app.swipeUp(velocity: .slow)
            try await take("\(part) recording, further down")
        }
        // Opened from an action item, where the page is at the words.
        app.goBack()
        let item = app.buttons.matching(NSPredicate(format: "label ENDSWITH 'Call the dentist'")).firstMatch
        if folded.exists || app.staticTexts["Tiles and paint for the kitchen"].exists {
            top()
            reach(item)
            if item.exists { item.tap(); try await take("9 opened from an action item") }
        }
    }
}

/// Made-up conversations, in the shapes of docs/api.
private enum Pictured {
    static let titles = ["Test recording and three reminders", "Tiles and paint for the kitchen", "Planning the spring trip"]

    static func recording(_ index: Int, _ asked: String, _ now: Date) -> [String: Any] {
        let items = URLComponents(string: String(asked.split(separator: " ")[1]))!.queryItems!
        let query = Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value!) })
        let start = now.addingTimeInterval([-3600, -5 * 3600, -26 * 3600][index])
        return ["id": "\(index)", "pendant_id": query["pendant_id"]!, "storage_instance": query["storage_instance"]!, "first_page": Int(query["first_page"]!)!,
                "last_page": 100_000, "started_at": start.formatted(.iso8601), "duration_ms": 35000, "has_encrypted_audio": false,
                "transcript_status": "ready", "title": titles[index]]
    }

    static func recordings(_ asked: [String], _ now: Date) -> Data {
        try! JSONSerialization.data(withJSONObject: ["restore_id": "r", "recordings": asked.indices.map { recording($0, asked[$0], now) }, "next_before": NSNull()])
    }

    static func item(_ index: Int, _ text: String, _ start: Int) -> [String: Any] { ["recording_id": "\(index)", "text": text, "start_ms": start, "end_ms": start + 500] }

    static func recaps(_ asked: [String], _ now: Date) -> Data {
        let r = asked.indices.map { recording($0, asked[$0], now) }
        let recaps: [[String: Any]] = [
            ["day": "2026-12-26", "status": "ready", "error": NSNull(), "recordings": [r[1], r[0]],
             "text": "You settled on white tiles and a warm gray for the kitchen, and made a short test recording. The tiles still have to be ordered, and the dentist is waiting for a call.",
             "action_items": [item(1, "Order 14 square meters of white tiles", 7320), item(0, "Call the dentist", 8280), item(0, "Send the project notes on Friday", 9600)]],
            ["day": "2026-12-25", "status": "ready", "error": NSNull(), "recordings": [r[2]],
             "text": "You talked through the spring trip and picked the second week of April.",
             "action_items": [item(2, "Book the train", 7320)]],
        ]
        return try! JSONSerialization.data(withJSONObject: ["restore_id": "r", "time_zone": "America/Chicago", "recaps": recaps, "next_before": NSNull()])
    }
}
