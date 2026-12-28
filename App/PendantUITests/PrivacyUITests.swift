import XCTest

/// The intent is App Review guidelines 2.5.14, 5.1.1 and 5.1.2(i): the app says what is recorded before
/// it connects a pendant, and sends a question to a company only after a yes to that company.
@MainActor
final class PrivacyUITests: XCTestCase {
    private let app = XCUIApplication()
    private let question = "What did I want to do about my teeth?"

    override func setUp() async throws { continueAfterFailure = false }

    func testSaysWhatIsRecordedBeforeTheFirstConnection() {
        app.launchArguments = ["-NothingSaved", "-AgreedToRecord", "NO"]
        app.launch()
        let connect = app.buttons["Connect pendant"], agree = app.buttons["Agree and connect"]
        XCTAssertTrue(connect.waitForExistence(timeout: 5))
        connect.tap()
        XCTAssertTrue(agree.waitForExistence(timeout: 5))
        for fact in ["not only yours", "cleared from the pendant", "has to agree"] { XCTAssertTrue(text(containing: fact).exists, fact) }
        app.attachScreenshot(to: self, named: "Before you connect")

        app.buttons["Cancel"].tap()
        XCTAssertTrue(agree.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Not connected"].exists)
        connect.tap()
        XCTAssertTrue(agree.waitForExistence(timeout: 5))
        agree.tap()
        XCTAssertTrue(app.staticTexts[app.length(seconds: 176)].waitForExistence(timeout: 40))

        // Once is enough. The argument would hide the saved yes.
        app.terminate()
        app.launchArguments = ["-NothingSaved"]
        app.launch()
        XCTAssertTrue(connect.waitForExistence(timeout: 5))
        connect.tap()
        XCTAssertTrue(app.staticTexts[app.length(seconds: 176)].waitForExistence(timeout: 40))
        XCTAssertFalse(agree.exists)
    }

    func testAsksBeforeAQuestionGoesToACompanyAndAgainForAnother() async throws {
        let server = try await StandInServer()
        server.useModel(at: "api.openai.com")
        connect(to: server)
        server.answer("GET /v1/search") { _ in Data(#"{"restore_id": "r1", "can_ask": true, "query": "", "results": []}"#.utf8) }
        server.answer("POST /v1/ask") { _ in .json("200 OK", Examples.data("ask-nothing-found")) }
        app.show("Search")
        let field = app.searchFields["Search recordings"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(question)

        ask()
        XCTAssertTrue(app.staticTexts["Send your questions to api.openai.com?"].waitForExistence(timeout: 5))
        XCTAssertTrue(text(containing: "already gets the words of every transcript").exists)
        app.attachScreenshot(to: self, named: "Before the first question")
        app.buttons["Don't send"].tap()
        ask()
        XCTAssertTrue(app.buttons["Send question"].waitForExistence(timeout: 5))
        XCTAssertEqual(server.questions, 0)
        app.buttons["Send question"].tap()
        XCTAssertTrue(app.staticTexts["No answer found"].waitForExistence(timeout: 5))
        XCTAssertEqual(server.questions, 1)
        app.goBack()

        ask()
        XCTAssertTrue(app.staticTexts["No answer found"].waitForExistence(timeout: 5))
        XCTAssertEqual(server.questions, 2)
        app.goBack()

        server.useModel(at: "openrouter.ai")
        ask()
        XCTAssertTrue(app.staticTexts["Send your questions to openrouter.ai?"].waitForExistence(timeout: 5))
        XCTAssertEqual(server.questions, 2)
    }

    func testSettingsSaysWhoGetsTheWordsAndTakesAYesBack() async throws {
        let server = try await StandInServer()
        connect(to: server)
        app.show("Settings")
        let row = app.buttons["Who gets your words"]
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        XCTAssertTrue(row.label.contains("Only your server"), row.label)
        // They come last on a long page, and a list has no rows for what is far below the screen.
        for page in ["Privacy policy", "Recording other people"] {
            app.bringIntoView(app.buttons[page])
            XCTAssertTrue(app.buttons[page].exists, page)
        }

        server.useModel(at: "api.openai.com")
        server.letIn("Claude on my laptop")
        row.tap()
        XCTAssertTrue(app.staticTexts["api.openai.com"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Claude on my laptop"].exists)
        let questions = app.switches["Send my questions too"]
        XCTAssertEqual(questions.value as? String, "0")
        app.attachScreenshot(to: self, named: "Who gets your words")
        for value in ["1", "0"] {
            questions.switches.firstMatch.tap()
            XCTAssertTrue(questions.wait(for: \.valueText, toEqual: value, timeout: 5))
        }
        app.goBack()
        for name in ["api.openai.com", "Claude on my laptop"] { XCTAssertTrue(row.label.contains(name), row.label) }
    }

    private func ask() {
        let ask = app.buttons["Ask “\(question)”"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        ask.tap()
    }

    private func text(containing words: String) -> XCUIElement {
        app.descendants(matching: .staticText).matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    private func connect(to server: StandInServer) {
        app.launch()
        app.forgetServer()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.staticTexts["Home recorder"].waitForExistence(timeout: 5))
        app.goBack()
    }
}

extension XCUIElement {
    var valueText: String { value as? String ?? "" }
}

private extension StandInServer {
    var questions: Int { requests.count { $0 == "POST /v1/ask" } }
}
