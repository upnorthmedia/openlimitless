import UIKit
import XCTest

/// The intent is the brand plan's "every filled iPhone button uses OnAccent for its label, or dark
/// mode is unreadable", and DESIGN.md's 4.5:1 for text.
@MainActor
final class FilledButtonUITests: XCTestCase {
    private typealias Pixel = (red: UInt8, green: UInt8, blue: UInt8)

    /// AccentColor in dark mode, which `--color-accent` in design/tokens.css owns.
    private let accent: Pixel = (0xf2, 0xee, 0xe6)
    private let app = XCUIApplication()
    private let appearance = XCUIDevice.shared.appearance

    override func setUp() async throws {
        continueAfterFailure = false
        XCUIDevice.shared.appearance = .dark
        app.launch()
    }

    override func tearDown() async throws { XCUIDevice.shared.appearance = appearance }

    func testLabelsCanBeReadInDarkMode() throws {
        try assertLabelCanBeRead(on: app.buttons["Connect pendant"])
        app.forgetServer()
        try assertLabelCanBeRead(on: app.buttons["Scan QR code"])
        app.goBack()
        app.buttons["Word list"].tap()
        try assertLabelCanBeRead(on: app.buttons["Connect to server"])
        app.show("Search")
        try assertLabelCanBeRead(on: app.buttons["Open Settings"])
    }

    /// DESIGN.md's largest text size, where these labels take two lines.
    func testALabelOnTwoLinesKeepsClearOfTheEdge() throws {
        // At the usual size, where the Server row is on the first screen.
        app.forgetServer()
        app.terminate()
        app.launchArguments = ["-NothingSaved", "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
        app.launch()
        try assertLabelKeepsClear(on: app.buttons["Connect pendant"])
        app.show("Settings")
        app.bringIntoView(app.buttons["Server"])
        app.buttons["Server"].tap()
        try assertLabelKeepsClear(on: app.buttons["Scan QR code"])
    }

    private func assertLabelKeepsClear(on button: XCUIElement) throws {
        app.bringIntoView(button)
        try assertLabelCanBeRead(on: button)
        app.attachScreenshot(to: self, named: "Largest text, \(button.label)")
        // In each row of pixels, from where the fill starts and ends to the first and last of a letter.
        let gaps = try rows(of: XCTUnwrap(button.screenshot().image.cgImage)).compactMap { row -> Int? in
            guard let start = row.firstIndex(where: isAccent), let end = row.lastIndex(where: isAccent),
                  let first = row[start...end].firstIndex(where: isInk), let last = row[start...end].lastIndex(where: isInk)
            else { return nil }
            return min(first - start, end - last)
        }
        // 16 points at 3 pixels each. The round ends of iOS 26's own shape come to within 9.
        XCTAssertGreaterThanOrEqual(try XCTUnwrap(gaps.min()), 48, "\(button.label)")
    }

    /// Dark enough to be part of a letter on the light fill, and not only its soft edge.
    private func isInk(_ pixel: Pixel) -> Bool { contrast(pixel, accent) >= 3 }

    private func assertLabelCanBeRead(on button: XCUIElement) throws {
        XCTAssertTrue(button.waitForExistence(timeout: 5))
        // The app can open before iOS has turned dark, a question about the server dims the button,
        // and the server's answer moves it.
        let isFilled = NSPredicate { [self] _, _ in MainActor.assumeIsolated { (try? pixelsInFill(of: button).isEmpty) == false } }
        let filled = expectation(for: isFilled, evaluatedWith: nil)
        // Some new iOS 26.5 simulators save the switch to dark, and even report it, but stay light.
        filled.expectationDescription = "\(button.label) is filled with the dark mode accent. If the app is still light, "
            + "run `xcrun simctl ui booted appearance dark` and restart the simulator"
        wait(for: [filled], timeout: 10)
        let best = try pixelsInFill(of: button).map { contrast($0, accent) }.max() ?? 0
        XCTAssertGreaterThanOrEqual(best, 4.5, "\(button.label) in dark mode")
    }

    /// The fill and the label. In a list the button's picture is its whole row, whose own color
    /// would count as contrast.
    private func pixelsInFill(of button: XCUIElement) throws -> [Pixel] {
        try rows(of: XCTUnwrap(button.screenshot().image.cgImage)).flatMap { row -> ArraySlice<Pixel> in
            guard let start = row.firstIndex(where: isAccent), let end = row.lastIndex(where: isAccent) else { return [] }
            return row[start...end]
        }
    }

    private func isAccent(_ pixel: Pixel) -> Bool {
        // Converting the screen's color space to sRGB can round a value up or down.
        [(pixel.red, accent.red), (pixel.green, accent.green), (pixel.blue, accent.blue)].allSatisfy { abs(Int($0) - Int($1)) <= 2 }
    }

    private func rows(of picture: CGImage) throws -> [[Pixel]] {
        let context = try XCTUnwrap(CGContext(
            data: nil, width: picture.width, height: picture.height, bitsPerComponent: 8, bytesPerRow: picture.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        ))
        context.draw(picture, in: CGRect(x: 0, y: 0, width: picture.width, height: picture.height))
        let bytes = UnsafeRawBufferPointer(start: context.data, count: picture.width * picture.height * 4)
        return (0..<picture.height).map { y in
            (0..<picture.width).map { x in
                let start = (y * picture.width + x) * 4
                return (bytes[start], bytes[start + 1], bytes[start + 2])
            }
        }
    }

    /// WCAG 2.2 contrast ratio.
    private func contrast(_ one: Pixel, _ other: Pixel) -> Double {
        let shades = [one, other].map(luminance).sorted()
        return (shades[1] + 0.05) / (shades[0] + 0.05)
    }

    private func luminance(_ pixel: Pixel) -> Double {
        let linear = [pixel.red, pixel.green, pixel.blue].map { byte in
            let value = Double(byte) / 255
            return value <= 0.04045 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    }
}
