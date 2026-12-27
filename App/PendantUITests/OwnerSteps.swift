import notify
import XCTest

/// The simulator's Face ID. It is told who looks at it with the messages its Features menu sends.
@MainActor enum FaceID {
    static func enroll() {
        let name = "com.apple.BiometricKit.enrollmentChanged"
        var token: Int32 = 0
        notify_register_check(name, &token)
        notify_set_state(token, 1)
        notify_post(name)
        notify_cancel(token)
    }

    static func sees(owner: Bool) {
        notify_post("com.apple.BiometricKit_Sim.pearl.\(owner ? "match" : "nomatch")")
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
        // iOS asks once whether the app may use Face ID.
        let allow = XCUIApplication.system.alerts.buttons["Allow"]
        if allow.waitForExistence(timeout: 2) { allow.tap() }
        let isOn = NSPredicate(format: "value == '1'")
        XCTAssertTrue(ownerLooks { isOn.evaluate(with: self.lockSwitch) }, "The lock stayed off", file: file, line: line)
    }

    /// - Parameter isThere: whether an owner's face has opened the app.
    func unlock(file: StaticString = #filePath, line: UInt = #line) {
        let cover = staticTexts["Wordfob is locked"]
        XCTAssertTrue(ownerLooks { !cover.exists }, "The app stayed locked", file: file, line: line)
    }

    /// A look counts only while iOS is asking, and nothing says when it starts to.
    private func ownerLooks(until isDone: () -> Bool) -> Bool {
        let deadline = Date.now + 20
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
}
