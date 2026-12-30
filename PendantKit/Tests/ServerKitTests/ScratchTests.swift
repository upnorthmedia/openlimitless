import Foundation
import Testing
import TestSupport

@MainActor @Suite(.timeLimit(.minutes(1)), LeavesNothingRunning())
struct ScratchTests {
    #if os(macOS)
    /// Made-up files only, under a folder of this run's own.
    @Test func goesWithEverythingInItOnceItsRunIsOver() throws {
        let parent = Scratch.run.folder()
        let scratch = try Scratch(in: parent)
        let locked = scratch.folder().appending(path: "Shared")
        try FileManager.default.createDirectory(at: locked, withIntermediateDirectories: true)
        try Data("made up".utf8).write(to: locked.appending(path: "left.caf"))
        // A test that stops halfway can leave a folder that does not let its files be removed.
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: locked.path)

        try scratch.end()

        #expect(try FileManager.default.contentsOfDirectory(atPath: parent.path) == [])
    }
    #endif

    @Test func holdsWhatAPhoneSaves() async throws {
        let phone = try await Phone(idlePages(0..<1), pairedWith: nil)
        #expect(phone.pagesFile.path.hasPrefix(Scratch.run.root.path))
    }

    /// A folder taken straight from the system's temporary one stays there when its run is stopped.
    @Test func isWhereEveryPackageTestKeepsItsFiles() throws {
        let tests = URL(filePath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let others = try FileManager.default.subpathsOfDirectory(atPath: tests.path)
            .filter { $0.hasSuffix(".swift") && !URL(filePath: $0).lastPathComponent.hasPrefix("Scratch") }
        #expect(!others.isEmpty)
        for name in others {
            let source = try String(contentsOf: tests.appending(path: name), encoding: .utf8)
            #expect(!source.contains("temporaryDirectory"), "\(name) should use Scratch.run.folder()")
        }
    }
}
