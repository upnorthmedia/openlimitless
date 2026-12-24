import AVFoundation
import PendantKit
import SwiftUI

struct RecordingView: View {
    let recording: Recording

    @Environment(AppModel.self) private var model
    @State private var player: AVAudioPlayer?
    @State private var problem: String?

    var body: some View {
        VStack(spacing: 24) {
            if let problem {
                ContentUnavailableView("Can't play this recording", systemImage: "waveform.slash", description: Text(problem))
            } else if let player {
                if recording.hasEncryptedAudio {
                    Label("Part of this recording is encrypted and left out.", systemImage: "lock").font(.subheadline)
                }
                PlayerControls(player: player)
            } else {
                ProgressView("Opening recording")
            }
        }
        .padding()
        .navigationTitle(recording.title)
        .navigationSubtitleIfAvailable(recording.startedAt?.formatted(date: .long, time: .omitted) ?? "Date unknown")
        .task { await open() }
        .onDisappear(perform: close)
    }

    private func open() async {
        guard player == nil else { return }
        guard recording.duration > 0 else {
            problem = "It was encrypted for the Limitless app, and only Limitless had the key."
            return
        }
        do {
            let url = try await model.audioFile(for: recording)
            let opened = try AVAudioPlayer(contentsOf: url)
            // The view may have closed while the file was being prepared.
            guard !Task.isCancelled else {
                try? FileManager.default.removeItem(at: url)
                return
            }
            opened.prepareToPlay()
            player = opened
        } catch {
            problem = error.localizedDescription
        }
    }

    private func close() {
        guard let player else { return }
        player.stop()
        if let url = player.url { try? FileManager.default.removeItem(at: url) }
        self.player = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }
}

private struct PlayerControls: View {
    let player: AVAudioPlayer

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.2)) { _ in
            VStack(spacing: 24) {
                Slider(value: Binding(get: { player.currentTime }, set: { player.currentTime = $0 }), in: 0...player.duration)
                    .accessibilityLabel("Position")
                    .accessibilityValue(Self.time(player.currentTime))
                HStack {
                    Text(Self.time(player.currentTime)).accessibilityIdentifier("elapsed")
                    Spacer()
                    Text(Self.time(player.duration))
                }
                .font(.footnote)
                .monospacedDigit()
                .foregroundStyle(.secondary)
                HStack(spacing: 40) {
                    Button("Back 15 seconds", systemImage: "gobackward.15") { skip(-15) }.font(.title)
                    Button(player.isPlaying ? "Pause" : "Play", systemImage: player.isPlaying ? "pause.circle.fill" : "play.circle.fill") {
                        togglePlayback()
                    }
                    .font(.system(size: 64))
                    Button("Forward 15 seconds", systemImage: "goforward.15") { skip(15) }.font(.title)
                }
                .labelStyle(.iconOnly)
            }
        }
    }

    private func togglePlayback() {
        if player.isPlaying {
            player.pause()
        } else {
            // Plays even with the ring switch on silent.
            try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
            try? AVAudioSession.sharedInstance().setActive(true)
            player.play()
        }
    }

    private func skip(_ seconds: TimeInterval) {
        player.currentTime = min(max(0, player.currentTime + seconds), max(0, player.duration - 0.1))
    }

    private static func time(_ seconds: TimeInterval) -> String {
        Duration.seconds(seconds).formatted(.time(pattern: seconds >= 3600 ? .hourMinuteSecond : .minuteSecond))
    }
}

private extension View {
    @ViewBuilder func navigationSubtitleIfAvailable(_ subtitle: String) -> some View {
        if #available(iOS 26, *) { navigationSubtitle(subtitle) } else { self }
    }
}
