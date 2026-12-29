import Vision
import XCTest

/// Steps that several tests take through the app.
extension XCUIApplication {
    /// Goes to one of the menu's screens.
    func show(_ screen: String, file: StaticString = #filePath, line: UInt = #line) {
        let button = tabBars.buttons[screen]
        XCTAssertTrue(button.waitForExistence(timeout: 5), file: file, line: line)
        button.tap()
    }

    /// The first button that says these words. A row of a list says all that stands in it as one, and a line that
    /// begins a turn says who speaks and when ahead of its words.
    func button(with words: String) -> XCUIElement {
        buttons.matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    /// The first line of the open transcript with which somebody begins to speak. It says who and when ahead of the words.
    func turn(of name: String) -> XCUIElement {
        buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "\(name), ")).firstMatch
    }

    /// Presses the name of who begins to speak with a line. The line is one element, and has the name at its top left.
    func pressName(of turn: XCUIElement) {
        turn.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: 20, dy: 10)).tap()
    }

    /// Shows the words of the open recording, which come second once the server has summarized it.
    func openWords() {
        let words = buttons["Transcript"]
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        words.tap()
    }

    /// What a day says about itself, or the one line it is folded to once it is over: the newest recording is an hour
    /// old, so shortly after midnight it's yesterday's.
    func recap(_ start: String = "You made one short test recording", folded: String = "Recap") -> XCUIElement {
        let isEither = NSPredicate(format: "label BEGINSWITH %@ OR label BEGINSWITH %@", start, "\(folded) and 3 to-dos")
        return descendants(matching: .any).matching(isEither).firstMatch
    }

    /// What Settings says about the backup, which is one element.
    func backup(_ words: String) -> XCUIElement {
        descendants(matching: .any).matching(identifier: "Backup").matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    /// Ends on Settings, with everything the simulated pendant holds copied.
    func syncPendant() {
        show("Settings")
        if buttons["Connect pendant"].waitForExistence(timeout: 2) { connectPendant() }
        XCTAssertTrue(staticTexts["Up to date"].waitForExistence(timeout: 40))
    }

    /// From anywhere on Settings, whose first rows are gone once it is scrolled far enough.
    func syncAgain() {
        let sync = buttons["Sync now"]
        for _ in 1...4 where !(sync.exists && sync.isHittable) { swipeDown() }
        sync.tap()
    }

    /// The first time on a simulator, the app says what is recorded before it connects.
    func connectPendant() {
        let connect = buttons["Connect pendant"], agree = buttons["Agree and connect"]
        connect.tap()
        let deadline = Date.now + 10
        while !agree.exists, connect.exists, .now < deadline {}
        if agree.exists { agree.tap() }
    }

    func openServerScreen() {
        if navigationBars["Server"].exists { return }
        show("Settings")
        let row = buttons["Server"]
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

    /// Scrolls until the element is clear of the clock and the menu. The largest text puts much of a
    /// page below the first screen, and a list only builds the rows near it.
    func bringIntoView(_ element: XCUIElement) {
        for _ in 0..<12 where !(element.exists && element.frame.minY > 60 && element.frame.maxY < frame.height - 100) {
            let start = coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: 0.7))
            let end = coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: 0.5))
            start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.2)
        }
    }

    /// Opens the server's pairing link, and ends on Recordings.
    func connect(to server: StandInServer) {
        open(pairingLink(to: server))
        acceptPairingLink()
        // The question stays while the app connects, and takes a tap that comes before it is gone. The app
        // gives a request 15 seconds, and the first one on a new simulator can take most of them.
        let isConnected = navigationBars["Pairing link"].waitForNonExistence(timeout: 20)
        XCTAssertTrue(isConnected, "The page still shows \(staticTexts.allElementsBoundByIndex.map(\.label))")
        show("Settings")
        let row = staticTexts.matching(NSPredicate(format: "label CONTAINS 'Home recorder'")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        show("Recordings")
    }

    func pairingLink(to server: StandInServer) -> URL {
        let address = server.address.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!
        return URL(string: "wordfob://pair?server=\(address)&code=\(StandInServer.code)")!
    }

    func acceptPairingLink() {
        XCTAssertTrue(navigationBars["Pairing link"].waitForExistence(timeout: 5))
        buttons["Connect to server"].firstMatch.tap()
    }

    /// Where an app that was started with `-NothingSaved -EmptyStoreID` keeps its pages. The simulator
    /// keeps every app's folder beside this test's own.
    static func temporaryPageStore(id: UUID) throws -> URL {
        let manager = FileManager.default
        let apps = URL(filePath: NSHomeDirectory()).deletingLastPathComponent()
        let folders = try manager.contentsOfDirectory(at: apps, includingPropertiesForKeys: nil)
        return try XCTUnwrap(folders.lazy.map { $0.appending(path: "tmp/\(id.uuidString)/pages.sqlite") }
            .first { manager.fileExists(atPath: $0.path) })
    }

    func goBack() { navigationBars.buttons.firstMatch.tap() }

    var shareSheet: XCUIElement { otherElements["ActivityListView"].firstMatch }

    func closeShareSheet() {
        let close = buttons["Close"].firstMatch
        if close.exists {
            close.tap()
        } else {
            // From iOS 26 on it has no button for it, and closes when something beside it is pressed. It is
            // another process's, so XCTest doesn't wait until it has slid in, and a press before that does nothing.
            func place() -> CGFloat? { try? coordinate(ofWord: "Copy").screenPoint.y.rounded() }
            var (before, now) = (place(), place())
            for _ in 0..<20 where now == nil || now != before { (before, now) = (now, place()) }
            coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.1)).tap()
        }
        XCTAssertTrue(shareSheet.waitForNonExistence(timeout: 5))
    }

    /// What the app has in one of its folders, such as "tmp/Shared", by name. The simulator keeps every
    /// app's folder beside the tests' own.
    func files(in folder: String) throws -> [URL] {
        let apps = URL(filePath: NSHomeDirectory()).deletingLastPathComponent()
        let folders = try FileManager.default.contentsOfDirectory(at: apps, includingPropertiesForKeys: nil)
        let files = folders.compactMap { FileManager.default.enumerator(at: $0.appending(path: folder), includingPropertiesForKeys: nil) }
            .flatMap { $0.compactMap { $0 as? URL } }
        return files.filter { !$0.hasDirectoryPath }.sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    func attachScreenshot(to test: XCTestCase, named name: String) {
        let attachment = XCTAttachment(screenshot: screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        test.add(attachment)
    }

    /// Finds a word in the picture of the screen. A line is one element to the accessibility tree,
    /// as VoiceOver needs it, so the tree can't say where a word is.
    /// - Parameter line: where the word has to be, when other parts of the screen have it too.
    func coordinate(ofWord word: String, in line: XCUIElement? = nil) throws -> XCUICoordinate {
        let place = line?.frame ?? frame
        for text in try writtenOnScreen() {
            guard let range = text.string.range(of: word), let box = try text.boundingBox(for: range)?.boundingBox,
                  place.contains(CGPoint(x: box.midX * frame.width, y: (1 - box.midY) * frame.height)) else { continue }
            return coordinate(withNormalizedOffset: CGVector(dx: box.midX, dy: 1 - box.midY))
        }
        throw NotOnScreen(word: word)
    }

    /// What a person can read in the picture of the screen, line by line.
    func writtenOnScreen() throws -> [VNRecognizedText] {
        let picture = try XCTUnwrap(screenshot().image.cgImage)
        let request = VNRecognizeTextRequest()
        try VNImageRequestHandler(cgImage: picture).perform([request])
        return request.results?.compactMap { $0.topCandidates(1).first } ?? []
    }

    /// Until "Done", pressing a word of the open recording corrects it.
    /// - Parameter menuOpen: runs while the recording's menu is open.
    func startCorrecting(menuOpen: () -> Void = {}) {
        buttons["More"].tap()
        let correct = buttons["Correct words"]
        XCTAssertTrue(correct.waitForExistence(timeout: 5))
        menuOpen()
        correct.tap()
        XCTAssertTrue(correct.waitForNonExistence(timeout: 5))
    }

    /// Presses a word while words are being corrected, writes another in its place and saves the line.
    func correct(_ word: String, to other: String) throws {
        try coordinate(ofWord: word).tap()
        type(other, saving: "Save words")
    }

    /// Types over what is selected in the sheet for a correction, and waits until the server has it.
    func type(_ text: String, saving verb: String) {
        let save = buttons[verb]
        XCTAssertTrue(save.waitForExistence(timeout: 5))
        typeText(text)
        save.tap()
        XCTAssertTrue(save.waitForNonExistence(timeout: 10))
    }

    /// The name of the page, which for a recording is the time it started.
    var pageTitle: String { navigationBars.firstMatch.identifier }

    /// What a clock can show some seconds after a recording's title, which doesn't say its own seconds. Read
    /// and written as the app does, so it holds in every region.
    func clock(_ seconds: Double, after title: String) throws -> [String] {
        let start = try Date(title.replacing("\u{00A0}", with: "\u{202F}"), strategy: Self.clock.parseStrategy)
        return [0, 60].map { clock(start + seconds + $0) }
    }

    /// The time as the app writes it. Its font has no narrow space, so it has the usual one before "PM".
    func clock(_ time: Date) -> String { time.formatted(Self.clock).replacing("\u{202F}", with: "\u{00A0}") }

    private static let clock = Date.FormatStyle(date: .omitted, time: .shortened)

    /// A recording's length as the app writes it.
    func length(seconds: Int) -> String {
        Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .condensedAbbreviated, maximumUnitCount: 2))
    }

    struct Line: Equatable {
        let words: String
        let top: CGFloat
        let middle: CGFloat
    }

    /// Every line that is drawn, all at the same moment, so a page that moves can't mix two places.
    func linesNow() throws -> [Line] {
        func lines(in element: any XCUIElementSnapshot) -> [Line] {
            guard element.elementType == .button, element.label.contains(" ") else { return element.children.flatMap(lines) }
            // The name and the time in it can be pressed by themselves. VoiceOver never stops there, but XCTest lists them.
            return [Line(words: element.label, top: element.frame.minY, middle: element.frame.midY)]
        }
        return lines(in: try snapshot())
    }

    /// Scrolls into a transcript, as somebody who reads it does.
    /// - Returns: what is said in the middle of the screen, once the page has come to rest.
    func scrollToSomeLine() throws -> Line {
        let top = try linesNow()
        swipeUp(velocity: .slow)
        // The page slides on after a finger leaves it.
        var before = try linesNow()
        while case let now = try linesNow(), now != before { before = now }
        // At the top a page may move its words, so what is measured there says nothing. The page is not
        // swiped again, because that would hide one that ignores a finger.
        XCTAssertNotEqual(before, top, "The page did not move when it was swiped")
        let middle = windows.firstMatch.frame.midY
        return try XCTUnwrap(before.min { abs($0.middle - middle) < abs($1.middle - middle) })
    }

    /// "2:41" as seconds.
    func seconds(_ clock: String) throws -> Int {
        try clock.split(separator: ":").map { try XCTUnwrap(Int($0)) }.reduce(0) { $0 * 60 + $1 }
    }

    private struct NotOnScreen: Error { let word: String }
}

extension String {
    /// For comparing a clock time with what was read off the screen: text recognition can miss the narrow
    /// space iOS puts before "PM", as in "2:12PM".
    var spaceless: String { filter { !$0.isWhitespace } }
}
