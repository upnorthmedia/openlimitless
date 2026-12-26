import AVFoundation
import Observation

/// Plays one recording from a file made by `OpusFile`, and says where it is.
@MainActor @Observable
public final class RecordingPlayer {
    /// Seconds from the start.
    public private(set) var time: TimeInterval = 0
    public private(set) var isPlaying = false
    public let duration: TimeInterval
    public let url: URL

    private let player: AVAudioPlayer
    private var clock: Task<Void, Never>?

    public init(contentsOf url: URL) throws {
        self.url = url
        #if os(iOS)
        // Plays even with the ring switch on silent. Set before the player is prepared, which activates the
        // session: set after, the first 40 ms ignore the volume, and are heard in a simulator at 0.
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
        #endif
        player = try AVAudioPlayer(contentsOf: url)
        player.prepareToPlay()
        duration = player.duration
    }

    /// The unit of a transcript's word times. Rounded, because 8.68 seconds can come back as 8.6799.
    public var milliseconds: Int { Int((time * 1000).rounded()) }

    public func play() {
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setActive(true)
        #endif
        player.play()
        update()
        clock?.cancel()
        clock = Task { [weak self] in
            // Often enough that the mark keeps up with short words, which last about 100 ms.
            while (try? await Task.sleep(for: .milliseconds(50))) != nil, let self {
                update()
                // Playback also ends by itself, at the end or when a call comes in.
                guard isPlaying else { return }
            }
        }
    }

    public func pause() {
        player.pause()
        update()
    }

    /// Goes to a time without starting or stopping playback.
    public func seek(to seconds: TimeInterval) {
        // Going to the very end would start over at 0.
        player.currentTime = min(max(0, seconds), max(0, duration - FlashPage.packetDuration))
        update()
    }

    public func play(fromMilliseconds start: Int) {
        seek(to: Double(start) / 1000)
        if !isPlaying { play() }
    }

    /// Stops and lets other apps' audio continue.
    public func close() {
        clock?.cancel()
        player.stop()
        update()
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        #endif
    }

    private func update() {
        if time != player.currentTime { time = player.currentTime }
        if isPlaying != player.isPlaying { isPlaying = player.isPlaying }
    }
}
