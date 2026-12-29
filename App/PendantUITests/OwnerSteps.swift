import LocalAuthentication
import notify
import XCTest

/// The simulator's Face ID. It is told who looks at it with the messages its Features menu sends.
@MainActor enum FaceID {
    private static let enrollmentChanged = "com.apple.BiometricKit.enrollmentChanged"

    /// Held until the tests end. iOS drops the state of a message once no program is registered for it. Only the Home
    /// Screen is for this one, so the face would be gone whenever that ends and starts again.
    private static let enrollment: Int32 = {
        var token: Int32 = 0
        notify_register_check(enrollmentChanged, &token)
        return token
    }()

    /// Ends once iOS knows the face. For a moment it still answers that none is enrolled, and asks for the passcode.
    static func enroll(file: StaticString = #filePath, line: UInt = #line) {
        notify_set_state(enrollment, 1)
        notify_post(enrollmentChanged)
        let isKnown = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
            LAContext().canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil)
        }, object: nil)
        XCTAssertEqual(XCTWaiter.wait(for: [isKnown], timeout: 30), .completed, "iOS doesn't know the face", file: file, line: line)
    }

    static func sees(owner: Bool) {
        notify_post("com.apple.BiometricKit_Sim.pearl.\(owner ? "match" : "nomatch")")
    }

    /// Ends on iOS's question whether to try again.
    static func refusesAStranger(file: StaticString = #filePath, line: UInt = #line) {
        let cancel = XCUIApplication.system.buttons["Cancel"].firstMatch
        for _ in 0..<20 where !cancel.exists {
            sees(owner: false)
            _ = cancel.waitForExistence(timeout: 1)
        }
        XCTAssertTrue(cancel.exists, "iOS didn't refuse the face", file: file, line: line)
    }
}

extension XCUIApplication {
    /// iOS itself: the Home Screen, its questions and its notifications.
    static let system = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    /// What went wrong is read out with its name.
    var lockSwitch: XCUIElement { switches.matching(NSPredicate(format: "label BEGINSWITH 'Lock with Face ID'")).firstMatch }

    /// Starts anywhere in the unlocked app, and ends on Settings.
    func turnOnLock(file: StaticString = #filePath, line: UInt = #line) {
        show("Settings")
        bringIntoView(lockSwitch)
        lockSwitch.switches.firstMatch.tap()
        let allow = XCUIApplication.system.alerts.buttons["Allow"]
        // The cover may hide the switch until iOS has taken its question away.
        let on = switches.matching(NSPredicate(format: "label BEGINSWITH 'Lock with Face ID' AND value == '1'")).firstMatch
        let isOn = ownerLooks {
            // iOS asks once whether the app may use Face ID.
            if allow.exists { allow.tap() }
            return on.exists
        }
        XCTAssertTrue(isOn, "The lock stayed off", file: file, line: line)
    }

    /// A stranger tries to turn it off, and gives up.
    func failToTurnOffLock(file: StaticString = #filePath, line: UInt = #line) {
        lockSwitch.switches.firstMatch.tap()
        FaceID.refusesAStranger(file: file, line: line)
        XCUIApplication.system.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(lockSwitch.wait(for: \.isEnabled, toEqual: true, timeout: 15), file: file, line: line)
        XCTAssertEqual(lockSwitch.value as? String, "1", file: file, line: line)
    }

    func unlock(file: StaticString = #filePath, line: UInt = #line) {
        let cover = staticTexts["Wordfob is locked"]
        XCTAssertTrue(cover.waitForExistence(timeout: 10), "The app isn't locked", file: file, line: line)
        XCTAssertTrue(ownerLooks { !cover.exists }, "The app stayed locked", file: file, line: line)
    }

    /// A look counts only while iOS is asking, and nothing says when it starts to.
    private func ownerLooks(until isDone: () -> Bool) -> Bool {
        // A slow Mac can stand still for a minute in the middle of this.
        let deadline = Date.now + 90
        while !isDone() {
            guard .now < deadline else { return false }
            FaceID.sees(owner: true)
            _ = XCTWaiter.wait(for: [XCTestExpectation()], timeout: 0.5)
        }
        return true
    }

    /// Everything the app itself can be read to say, by a person or by VoiceOver.
    var everythingSaid: [String] {
        descendants(matching: .any).allElementsBoundByIndex.map(\.label).filter { !$0.isEmpty }
    }

    /// The cover's own words, and nothing under it.
    func assertOnlyTheCoverShows(saying more: String..., file: StaticString = #filePath, line: UInt = #line) throws {
        XCTAssertTrue(staticTexts["Wordfob is locked"].waitForExistence(timeout: 10), file: file, line: line)
        let said = Set(everythingSaid)
        XCTAssertEqual(said.subtracting(["Wordfob", "Wordfob is locked", "Lock", "Unlock Wordfob"]), Set(more), file: file, line: line)
        // What is only drawn isn't in the tree.
        let words = try writtenOnScreen().map(\.string).joined(separator: "\n")
        for hidden in ["Recordings", "Settings", " min", " sec", "Pairing"] where !more.contains(where: { $0.contains(hidden) }) {
            XCTAssertFalse(words.contains(hidden), words, file: file, line: line)
        }
    }
}
