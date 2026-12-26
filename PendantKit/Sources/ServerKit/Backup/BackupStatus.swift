import Foundation

/// Where the backup of everything saved on this phone stands. DESIGN.md fixes the words for it.
public enum BackupStatus: Equatable, Sendable {
    /// The server has confirmed every saved page, the last of them at this time.
    case backedUp(at: Date)
    /// - Parameters:
    ///   - done: recordings finished since this backup began. A recording counts once all of it is confirmed.
    ///   - total: recordings that weren't backed up when it began. Zero when all that is left is
    ///     what the pendant saved between recordings.
    ///   - progress: from 0 to 1.
    case backingUp(done: Int, total: Int, progress: Double)
    /// - Parameter recordings: how many aren't fully backed up.
    case waiting(recordings: Int, for: BackupProblem?)
    case serverNotReachable(recordings: Int)
}

/// Why a backup stopped before it was done.
public enum BackupProblem: Equatable, Sendable {
    /// This phone has no network.
    case offline
    case server(ServerError)
    /// The server refused some pages twice: their bytes didn't match their hash.
    case refusedPages
    /// The saved pages can't be read, or what was confirmed can't be written down.
    case storage
}

/// Where the backup of one recording stands.
public enum RecordingBackup: Equatable, Sendable {
    case backedUp, backingUp, waiting
}
