import os
import XCTest

/// The intent is that a person can see, add and remove the words the server should know in Settings,
/// and that without a server the list says it needs one.
@MainActor
final class WordListUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() async throws {
        continueAfterFailure = false
        // With saved recordings, each new try of a failing backup moves the rows, and a tap in that moment is lost.
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        app.forgetServer()
        app.goBack()
    }

    func testWithoutAServerItSaysSoAndLeadsToOne() {
        openList()
        XCTAssertTrue(app.staticTexts["The word list needs your server"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.textFields["Name or word"].exists)
        app.attachScreenshot(to: self, named: "Word list without a server")
        app.buttons["Connect to server"].tap()
        XCTAssertTrue(app.buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    func testAddsAndRemovesWords() async throws {
        let server = try await StandInServer()
        let words = server.keepsWords(["Tavrin", "Oskeva Lane", "Kubernetes"])
        connect(to: server)
        openList()
        XCTAssertTrue(app.staticTexts["Oskeva Lane"].waitForExistence(timeout: 5))
        app.attachScreenshot(to: self, named: "Word list")

        let field = app.textFields["Name or word"]
        XCTAssertFalse(app.buttons["Add word"].isEnabled)
        field.tap()
        field.typeText("Kofi")
        app.buttons["Add word"].tap()
        XCTAssertTrue(app.staticTexts["Kofi"].waitForExistence(timeout: 5))
        XCTAssertEqual(words.withLock { $0 }, ["Tavrin", "Oskeva Lane", "Kubernetes", "Kofi"])
        // Return adds the next one, without another press on the field.
        app.typeText("Ngozi\n")
        XCTAssertTrue(app.staticTexts["Ngozi"].waitForExistence(timeout: 5))

        // Swiping a row away needs a gesture, so there has to be a button for it too.
        app.buttons["Edit"].tap()
        app.images.matching(identifier: "minus.circle.fill").element(boundBy: 1).tap()
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.staticTexts["Oskeva Lane"].waitForNonExistence(timeout: 5))
        await fulfillment(of: [expectation(for: NSPredicate { _, _ in
            words.withLock { $0 } == ["Tavrin", "Kubernetes", "Kofi", "Ngozi"]
        }, evaluatedWith: nil)], timeout: 5)
        app.buttons["Done"].tap()

        server.stop()
        field.tap()
        field.typeText("Anneke")
        app.buttons["Add word"].tap()
        XCTAssertTrue(app.alerts["Can't add “Anneke”"].waitForExistence(timeout: 20))
        app.attachScreenshot(to: self, named: "A word that could not be added")
        app.alerts.buttons["Close"].tap()
        XCTAssertEqual(field.value as? String, "Anneke")
    }

    /// The keyboard covers the words that Edit is pressed for, all of them at the largest text.
    func testEditPutsTheKeyboardAway() async throws {
        let server = try await StandInServer()
        _ = server.keepsWords(["Tavrin"])
        connect(to: server)
        openList()
        let field = app.textFields["Name or word"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        app.buttons["Edit"].tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Done"].exists)
    }

    /// The server takes 40, and refuses the whole list when there are more.
    func testAFullListTakesNoMoreWords() async throws {
        let server = try await StandInServer()
        _ = server.keepsWords((1...40).map { "Name \($0)" })
        connect(to: server)
        openList()
        XCTAssertTrue(app.staticTexts["The list is full. Remove a word to add another."].waitForExistence(timeout: 5))
        XCTAssertFalse(app.textFields["Name or word"].exists)
        app.attachScreenshot(to: self, named: "Full word list")
        app.staticTexts["Name 1"].swipeLeft()
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.textFields["Name or word"].waitForExistence(timeout: 5))
    }

    /// Opening a pairing link would start the app again.
    private func connect(to server: StandInServer) {
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
    }

    private func openList() {
        app.show("Settings")
        let row = app.buttons["Word list"]
        app.bringIntoView(row)
        row.tap()
        XCTAssertTrue(app.navigationBars["Word list"].waitForExistence(timeout: 5))
    }
}

private extension StandInServer {
    /// Answers as the server does, from a list it keeps.
    func keepsWords(_ words: [String]) -> OSAllocatedUnfairLock<[String]> {
        let kept = OSAllocatedUnfairLock(initialState: words)
        let answer: @Sendable () -> Answer = {
            .json("200 OK", try! JSONSerialization.data(withJSONObject: ["restore_id": "r1", "words": kept.withLock { $0 }]))
        }
        self.answer("GET /v1/vocabulary") { (_: Request) in answer() }
        self.answer("PUT /v1/vocabulary") { (request: Request) in
            let words = request.json["words"] as? [String] ?? []
            kept.withLock { $0 = words }
            return answer()
        }
        return kept
    }
}
