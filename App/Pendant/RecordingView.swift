import PendantKit
import ServerKit
import SwiftUI

struct RecordingView: View {
    let recording: Recording
    /// Where a search found its words. The recording opens at the first one.
    var matches: [SearchAnswer.Match] = []
    /// Where to open it otherwise, in milliseconds.
    var start = 0
    /// Whether it also plays from there without being asked.
    var playsAtOnce = false

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @Environment(\.transcripts) private var transcripts
    @Environment(Extras.self) private var extras
    @Environment(\.dismiss) private var dismiss
    @State private var player: RecordingPlayer?
    /// The app can have been locked again while the audio was being prepared, and nobody may hear it start then.
    @State private var isYetToPlay = false
    @State private var problem: String?
    @State private var sharing = Sharing()
    @State private var isCorrecting = false

    var body: some View {
        Group {
            if let problem {
                ContentUnavailableView("Can't play this recording", systemImage: "waveform.slash", description: Text(problem))
            } else if let player {
                if server.state == .notPaired {
                    VStack(spacing: 24) {
                        if recording.hasEncryptedAudio {
                            Label("Part of this recording is encrypted and left out.", systemImage: "lock").font(.subheadline)
                        }
                        PlayerControls(player: player)
                    }
                    .padding()
                    .frame(maxHeight: .infinity)
                    .offersMore(with: nil)
                } else {
                    PlayerWithTranscript(recording: recording, player: player, matches: matches, isCorrecting: $isCorrecting) {
                        PlayerControls(player: player)
                    }
                }
            } else {
                ProgressView("Opening recording")
            }
        }
        .navigationTitle(recording.title)
        .navigationBarTitleDisplayMode(.inline)
        .subtitle(recording.startedAt?.formatted(date: .long, time: .omitted) ?? "Date unknown", under: recording.title)
        // The player takes the menu's place.
        .toolbar(.hidden, for: .tabBar)
        .toolbar {
            if !isCorrecting { ToolbarItem(placement: .topBarTrailing) { DeleteButton(recordings: [recording]) } }
            // All of a recording that is only encrypted is left out, so it has nothing to share.
            if recording.duration > 0, !isCorrecting {
                ToolbarItem(placement: .topBarTrailing) {
                    if sharing.isPreparing {
                        ProgressView().accessibilityLabel("Preparing to share")
                    } else {
                        Button("Share", systemImage: "square.and.arrow.up") {
                            sharing.share([recording], asksFirst: false, model: model, server: server, transcripts: transcripts)
                        }
                    }
                }
            }
        }
        .presents(sharing)
        .task { await open() }
        .onChange(of: isYetToPlay && !extras.lock.isCovering) { _, isDue in
            guard isDue else { return }
            isYetToPlay = false
            player?.play()
        }
        // Someone may also delete it on another phone or in the web app while it plays here.
        .onChange(of: isDeleted, initial: true) { _, isDeleted in
            guard isDeleted else { return }
            close()
            dismiss()
        }
        .onDisappear(perform: close)
    }

    private var isDeleted: Bool { model.hidden.overlap(recording.pages, from: recording.source) }

    private func open() async {
        guard player == nil else { return }
        guard recording.duration > 0 else {
            problem = "It was encrypted for the Limitless app, and only Limitless had the key."
            return
        }
        do {
            try await model.openSound(of: recording) { file in
                // The page may have closed, or somebody deleted the recording, while the file was being prepared.
                guard !Task.isCancelled, !isDeleted else { throw CancellationError() }
                let opened = try RecordingPlayer(contentsOf: file)
                opened.seek(to: Double(matches.first?.startMs ?? start) / 1000)
                player = opened
            }
            isYetToPlay = playsAtOnce
        } catch where error is CancellationError || error is TemporaryCopies.Erased {
            // The page is closing.
        } catch {
            // The error's own words are the database's or the audio system's, which say nothing to do.
            problem = "This iPhone couldn't read it. Close the app and open it again."
        }
    }

    private func close() {
        guard let player else { return }
        player.close()
        model.copies.remove(player.url)
        self.player = nil
    }
}

private struct PlayerControls: View {
    let player: RecordingPlayer

    @Environment(\.verticalSizeClass) private var verticalSizeClass

    var body: some View {
        // On its side, an iPhone has no room for both rows and the words under them.
        let layout = verticalSizeClass == .compact ? AnyLayout(HStackLayout(spacing: 24)) : AnyLayout(VStackLayout(spacing: 12))
        layout {
            VStack(spacing: 4) {
                Slider(value: Binding(get: { player.time }, set: { player.seek(to: $0) }), in: 0...player.duration)
                    .accessibilityLabel("Position")
                    .accessibilityValue(time(player.time))
                HStack {
                    Text(time(player.time)).accessibilityIdentifier("elapsed")
                    Spacer()
                    // To the nearest second, like the length in the list.
                    Text(time(player.duration.rounded()))
                }
                .font(.footnote)
                .monospacedDigit()
                .foregroundStyle(.secondary)
            }
            HStack(spacing: 40) {
                Button("Back 15 seconds", systemImage: "gobackward.15") { player.seek(to: player.time - 15) }.font(.title2)
                Button(player.isPlaying ? "Pause" : "Play", systemImage: player.isPlaying ? "pause.circle.fill" : "play.circle.fill") {
                    if player.isPlaying { player.pause() } else { player.play() }
                }
                .font(.system(size: 54))
                // Whatever is under the glass would show through the symbol's cut-out shape.
                .symbolRenderingMode(.palette)
                .foregroundStyle(Color(.onAccent), .tint)
                Button("Forward 15 seconds", systemImage: "goforward.15") { player.seek(to: player.time + 15) }.font(.title2)
            }
            // Any larger, and these would outgrow the play button, which has one size.
            .dynamicTypeSize(...DynamicTypeSize.accessibility1)
            .labelStyle(.iconOnly)
        }
    }

    private func time(_ seconds: TimeInterval) -> String {
        RecordingPlayer.text(for: seconds, showsHours: player.duration >= 3600)
    }
}

private extension View {
    /// iOS 18 has no subtitle, so there one view shows both.
    @ViewBuilder func subtitle(_ subtitle: String, under title: String) -> some View {
        if #available(iOS 26, *) {
            navigationSubtitle(subtitle)
        } else {
            toolbar {
                ToolbarItem(placement: .principal) {
                    VStack(spacing: 0) {
                        Text(title).font(.headline)
                        Text(subtitle).font(.caption).foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isHeader)
                }
            }
        }
    }
}
