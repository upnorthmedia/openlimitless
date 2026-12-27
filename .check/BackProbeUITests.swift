import XCTest

@MainActor final class BackProbeUITests: XCTestCase {
    func testEveryPressOnBackLeavesTheRecording() async throws {
        let app = XCUIApplication()
        continueAfterFailure = true
        app.launch()
        app.forgetServer()
        app.goBack()
        app.syncPendant()
        let server = try await StandInServer()
        app.openServerScreen()
        app.connect(toServerAt: server.address, code: StandInServer.code)
        XCTAssertTrue(app.buttons["Disconnect from server"].waitForExistence(timeout: 20))
        app.goBack()
        let environment = ProcessInfo.processInfo.environment
        if environment["VERSION"] == "ours" {
            let open = app.buttons["Try sample recordings"]
            for _ in 0..<3 where !open.isHittable { app.swipeUp() }
            open.tap()
            XCTAssertTrue(app.staticTexts["19 sec"].waitForExistence(timeout: 20))
            app.buttons["Leave samples"].tap()
            XCTAssertTrue(open.waitForExistence(timeout: 20))
            app.swipeDown()
        }
        app.show("Recordings")
        let settings = app.tabBars.buttons["Settings"]
        let end = Date.now + (Double(environment["MINUTES"] ?? "") ?? 20) * 60
        var (rounds, lost) = (0, 0)
        while Date.now < end, lost < 6 {
            rounds += 1
            app.staticTexts["2 min, 56 sec"].firstMatch.tap()
            XCTAssertTrue(app.buttons["Play"].waitForExistence(timeout: 20))
            let pressed = Date.now
            app.goBack()
            if !settings.waitForExistence(timeout: 5) {
                lost += 1
                print("LOOK round \(rounds): Back was lost, pressed after \(pressed.timeIntervalSince1970)")
                for line in probe().suffix(40) { print("LOOK   \(line)") }
                app.goBack()
                print("LOOK a second press \(settings.waitForExistence(timeout: 5) ? "worked" : "was lost too")")
            } else if rounds == 3 {
                for line in probe().suffix(25) { print("LOOK normal: \(line)") }
            }
        }
        print("LOOK \(environment["VERSION"] ?? "?"): \(lost) of \(rounds) presses lost")
        XCTAssertEqual(lost, 0)
    }

    private func probe() -> [Substring] {
        let apps = URL(filePath: NSHomeDirectory()).deletingLastPathComponent()
        let folders = (try? FileManager.default.contentsOfDirectory(at: apps, includingPropertiesForKeys: nil)) ?? []
        return folders.compactMap { try? String(contentsOf: $0.appending(path: "Documents/back-probe.txt"), encoding: .utf8) }
            .flatMap { $0.split(separator: "\n") }
    }
}
