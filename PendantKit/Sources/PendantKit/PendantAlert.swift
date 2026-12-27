/// What someone has to know about their pendant without looking for it, because it costs them
/// audio or only they can fix it.
public enum PendantAlert: Equatable, Sendable {
    case notConnected
    case link(LinkProblem)
    case recordingOff
    case storageNearlyFull(PendantStatus.Storage)
    case audioMissing
    /// A sync that ran to its end missed audio, so trying again may not bring it.
    case audioHeldUp(HeldUpAudio)
    /// The last sync stopped early, with what it said about that.
    case syncFailed(String)
}

extension PendantSnapshot {
    /// The most urgent one, or nil when the pendant is fine, on its way or being looked for.
    ///
    /// Without a link nothing else is known. A pendant that isn't recording loses every word
    /// from now on, a nearly full one loses them later, and audio that didn't arrive is still
    /// on the pendant.
    public var alert: PendantAlert? {
        switch link {
        case .stopped: return .notConnected
        case .problem(let problem): return .link(problem)
        case .searching, .connecting: return nil
        case .connected: break
        }
        if isListening == false { return .recordingOff }
        if let storage, storage.isNearlyFull { return .storageNearlyFull(storage) }
        if case .finished = sync, let heldUp { return .audioHeldUp(heldUp) }
        return switch sync {
        case .finished(let summary) where summary.missingPages > 0: .audioMissing
        case .failed(let message): .syncFailed(message)
        case .idle, .running, .finished: nil
        }
    }
}

extension PendantStatus.Storage {
    /// Time to say that the pendant stops recording when it's full.
    public var isNearlyFull: Bool { usedFraction > 0.8 }
}
