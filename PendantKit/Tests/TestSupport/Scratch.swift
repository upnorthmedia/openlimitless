import Foundation

/// The folder that holds everything one test run keeps on disk. It is removed when the run's process ends,
/// however it ends: a shell waits for a pipe from this process to close, which the system does after a pass,
/// a failure, a crash or a kill. So nothing here waits for a `deinit`, which never runs for what a task
/// still holds.
public final class Scratch: Sendable {
    /// This run's.
    public static let run = try! Scratch(in: .temporaryDirectory)

    public let root: URL
    #if os(macOS)
    private let owner = Pipe()
    private let remover = Process()
    #endif

    public init(in parent: URL) throws {
        root = parent.appending(path: "wordfob-tests-\(UUID().uuidString)", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        #if os(macOS)
        remover.executableURL = URL(filePath: "/bin/sh")
        // Ignoring these lets it finish when every process of a run is told to stop.
        remover.arguments = ["-c", #"trap '' HUP INT TERM; cat; chmod -R u+rwx "$0"; rm -rf "$0""#, root.path]
        remover.standardInput = owner
        remover.standardOutput = FileHandle.nullDevice
        remover.standardError = FileHandle.nullDevice
        try remover.run()
        #endif
    }

    /// A place for one test's files. Nothing is made there yet.
    public func folder() -> URL { root.appending(path: UUID().uuidString) }

    #if os(macOS)
    /// What the end of the process does, now, and waits until the folder is gone.
    public func end() throws {
        try owner.fileHandleForWriting.close()
        remover.waitUntilExit()
    }
    #endif
}
