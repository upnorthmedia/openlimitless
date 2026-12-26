import Vision
import XCTest

/// Steps that several tests take through the app.
extension XCUIApplication {
    func openServerScreen() {
        let row = buttons.matching(NSPredicate(format: "label BEGINSWITH 'Server'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(navigationBars["Server"].waitForExistence(timeout: 5))
    }

    /// - Parameter asked: runs while the app asks whether to go on.
    func disconnect(_ title: String, asked: () -> Void = {}) {
        buttons[title].tap()
        XCTAssertTrue(sheets.buttons[title].waitForExistence(timeout: 5))
        asked()
        sheets.buttons[title].tap()
    }

    /// Ends on the Server screen, connected to nothing. The Keychain outlives the app, so an
    /// earlier run that stopped half way can leave a pairing.
    func forgetServer() {
        openServerScreen()
        for title in ["Disconnect from server", "Forget server"] where buttons[title].exists { disconnect(title) }
        XCTAssertTrue(buttons["Scan QR code"].waitForExistence(timeout: 5))
    }

    /// Types both on the Server screen.
    func connect(toServerAt address: String, code: String) {
        for (field, text) in [("Address", address), ("Code", code)] {
            textFields[field].tap()
            textFields[field].typeText(text)
        }
        buttons["Connect to server"].tap()
    }

    func syncPendant() {
        buttons["Connect pendant"].tap()
        XCTAssertTrue(staticTexts["Up to date"].waitForExistence(timeout: 40))
    }

    func goBack() { navigationBars.buttons.firstMatch.tap() }

    func attachScreenshot(to test: XCTestCase, named name: String) {
        let attachment = XCTAttachment(screenshot: screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        test.add(attachment)
    }

    /// Finds a word in the picture of the screen. A line is one element to the accessibility tree,
    /// as VoiceOver needs it, so the tree can't say where a word is.
    func coordinate(ofWord word: String) throws -> XCUICoordinate {
        let picture = try XCTUnwrap(screenshot().image.cgImage)
        let request = VNRecognizeTextRequest()
        try VNImageRequestHandler(cgImage: picture).perform([request])
        for text in request.results?.compactMap({ $0.topCandidates(1).first }) ?? [] {
            guard let range = text.string.range(of: word), let box = try text.boundingBox(for: range)?.boundingBox else { continue }
            return coordinate(withNormalizedOffset: CGVector(dx: box.midX, dy: 1 - box.midY))
        }
        throw NotOnScreen(word: word)
    }

    private struct NotOnScreen: Error { let word: String }
}
