import XCTest

/// What every UI test starts from, so that a failed check ends its test and is named.
///
/// XCTest ends a test at a failed check by raising an exception, which can't pass through Swift
/// concurrency. An `async` test then never returns, or takes the whole run down with it. So a test
/// and its steps are never `async`: they wait with `wait(for:timeout:)`. What `setUp` and `tearDown`
/// would do goes in `start` and `finish`.
@MainActor
class UITestCase: XCTestCase {
    /// Turns an async test away without starting it: failing a check once it has started would end the
    /// whole test process.
    nonisolated override func invokeTest() {
        // Objective-C knows an async test by this other name.
        let method = name.dropLast().split(separator: " ").last ?? ""
        if responds(to: Selector(("\(method)WithCompletionHandler:"))) {
            return XCTFail("\(method) is async, so a failed check in it can't end it")
        }
        super.invokeTest()
    }

    nonisolated override func setUp() {
        nonisolated(unsafe) let test = self
        MainActor.assumeIsolated {
            test.continueAfterFailure = false
            test.start()
        }
    }

    nonisolated override func tearDown() {
        nonisolated(unsafe) let test = self
        MainActor.assumeIsolated { test.finish() }
    }

    /// Runs before each test.
    func start() {}

    /// Runs after each test, a failed one too.
    func finish() {}
}
