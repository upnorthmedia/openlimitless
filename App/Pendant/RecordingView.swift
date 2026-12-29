import PendantKit
import ServerKit
import SwiftUI

struct RecordingView: View {
    let recording: Recording
    /// Where a search found its words. The recording opens at the first one.
    var matches: [SearchAnswer.Match] = []
    /// The moment to open it at otherwise, in milliseconds. Nil when nobody asked for one.
    var start: Int?
    /// Whether it also plays from there without being asked.
    var playsAtOnce = false

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.transcripts) private var transcripts
    @Environment(Extras.self) private var extras
    @Environment(\.dismiss) private var dismiss
    @State private var player: RecordingPlayer?
    /// The app can have been locked again while the audio was being prepared, and nobody may hear it start then.
    @State private var isYetToPlay = false
    @State private var problem: String?
    @State private var sharing = Sharing()
    @State private var isCorrecting = false
    @State private var hasBandGone = false

    var body: some View {
        Group {
            if let player, server.state != .notPaired {
                PlayerWithTranscript(
                    recording: recording, player: player, matches: matches,
                    opensAtWords: playsAtOnce || start != nil || !matches.isEmpty, isCorrecting: $isCorrecting
                )
            } else {
                RecordingPage(title: title ?? recording.title, hasBandGone: $hasBandGone) {
                    if let problem {
                        Notice("Can't play this recording", systemImage: "waveform.slash", detail: problem).onThePage()
                    } else if player == nil {
                        ProgressView("Opening recording").frame(maxWidth: .infinity).padding(.top, 40)
                    }
                } band: {
                    RecordingHeader(recording: recording, title: title)
                }
                .safeAreaInset(edge: .bottom, spacing: 0) { if let player { PlayerBand(player: player).offersMore(with: nil) } }
            }
        }
        // Nothing is typed on this page. iOS 18 still makes room for the keyboard of a sheet over it, and the player
        // would jump as that sheet closes.
        .ignoresSafeArea(.keyboard, edges: .bottom)
        .navigationTitle(recording.title)
        .navigationBarTitleDisplayMode(.inline)
        // The player takes the menu's place.
        .toolbar(.hidden, for: .tabBar)
        .toolbar {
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
            if !isCorrecting { ToolbarItem(placement: .topBarTrailing) { DeleteButton(recordings: [recording]) } }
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

    private var title: String? { summaries.title(of: recording.key, without: model.hidden) }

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
                opened.seek(to: Double(matches.first?.startMs ?? start ?? 0) / 1000)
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
