import PendantKit
import ServerKit
import SwiftUI

extension Recording {
    var key: RecordingKey {
        RecordingKey(pendantId: source.deviceID, storageInstance: source.storageInstance, firstPage: pages.lowerBound)
    }
}

extension TranscriptCache {
    static let app = TranscriptCache(folder: .applicationSupportDirectory.appending(path: "Transcripts"))
}

extension EnvironmentValues {
    /// Where transcripts are kept. The samples have a place of their own.
    @Entry var transcripts = TranscriptCache.app
}

extension View {
    /// A server's transcripts leave this iPhone together with its pairing, or when another takes its place.
    func forgetsTranscriptsWhenDisconnected() -> some View { modifier(TranscriptForgetter()) }
}

private struct TranscriptForgetter: ViewModifier {
    @Environment(ServerConnection.self) private var server

    func body(content: Content) -> some View {
        // Nil while the pairing can't be read, because there may be one.
        let serverID: String?? = server.state == .unreadable ? nil : .some(server.serverID)
        content.task(id: serverID) {
            // What can't be removed is tried again the next time the app opens.
            if let serverID { try? await TranscriptCache.app.removeAll(except: serverID) }
        }
    }
}

/// The player, and under it the recording's words or why there are none yet.
struct PlayerWithTranscript<Player: View>: View {
    let recording: Recording
    let player: RecordingPlayer
    /// What was searched for, marked in the words.
    let matches: [SearchAnswer.Match]
    @ViewBuilder let controls: Player

    @Environment(ServerConnection.self) private var server
    @Environment(\.transcripts) private var cache
    @State private var transcript: RecordingTranscript?
    /// The times in `matches` belong to the transcript of the server that was searched.
    @State private var hasLeftSearchedServer = false

    var body: some View {
        TranscriptScroller(player: player, transcript: readyTranscript, summary: transcript?.summary) {
            if recording.hasEncryptedAudio {
                Label("Part of this recording is encrypted and left out.", systemImage: "lock").font(.subheadline)
            }
            SummarySection(summary: transcript?.summary, recording: recording, player: player)
            switch transcript?.state {
            case nil, .loading:
                ProgressView("Opening transcript").frame(maxWidth: .infinity).padding(.top, 40)
            case .ready(let words) where words.segments.isEmpty:
                ContentUnavailableView(
                    "No words found", systemImage: "waveform",
                    description: Text("Your server didn't hear anyone speak. You can still play the recording.")
                )
            case .ready(let words):
                TranscriptLines(transcript: words, recording: recording, player: player, matches: hasLeftSearchedServer ? [] : matches)
            case .notReady:
                ContentUnavailableView(
                    "Transcript not ready", systemImage: "clock",
                    description: Text("It appears here when your server finishes it. You can play the recording now.")
                )
            case .failed:
                ContentUnavailableView(
                    "Could not transcribe", systemImage: "exclamationmark.triangle",
                    description: Text("Your server couldn't turn this recording into text. You can still play it.")
                )
            case .unavailable(let error):
                ServerProblem(error: error, title: "Can't get the transcript")
            }
            if transcript?.isMissingTheEnd == true {
                Label("The rest isn't transcribed yet. It appears here when your server finishes it.", systemImage: "clock")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.top, 8)
            }
        } controls: {
            controls
        }
        .onChange(of: transcript?.state) { old, new in
            // Said only to someone who was waiting for it.
            if old == .notReady, case .ready = new { AccessibilityNotification.Announcement("Transcript ready").post() }
        }
        .onChange(of: server.serverID) { hasLeftSearchedServer = true }
        .task(id: server.isPaired ? server.serverID : nil) {
            let transcript = RecordingTranscript(
                of: recording.key, lastPage: recording.pages.upperBound, connection: server, cache: cache
            )
            self.transcript = transcript
            await transcript.follow()
        }
    }

    private var readyTranscript: Transcript? {
        if case .ready(let words) = transcript?.state { words } else { nil }
    }
}

/// Why the server gave nothing, where its answer would be.
struct ServerProblem: View {
    let error: ServerError
    /// Used unless the server simply didn't answer, which has a name of its own.
    let title: String

    var body: some View {
        if error == .notReachable {
            ContentUnavailableView(
                "Server not reachable", systemImage: "exclamationmark.triangle",
                description: Text("Check that it's running and that this iPhone can reach its network. The app keeps trying.")
            )
        } else {
            ContentUnavailableView {
                Label(title, systemImage: "exclamationmark.triangle")
            } description: {
                Text(error.localizedDescription)
            } actions: {
                if error == .deviceRefused { NavigationLink("Connect to server") { ServerView() }.fontWeight(.semibold) }
            }
        }
    }
}
