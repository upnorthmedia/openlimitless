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
    /// Whether pressing words corrects them instead of playing them.
    @Binding var isCorrecting: Bool
    @ViewBuilder let controls: Player

    @Environment(AppModel.self) private var model
    @Environment(ServerConnection.self) private var server
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.transcripts) private var cache
    @Environment(Extras.self) private var extras
    @State private var transcript: RecordingTranscript?
    @State private var correcting: Correcting?
    @State private var people: NamedPeople?
    /// Who the person is asked about.
    @State private var asked: Transcript.Speaker?
    /// The times in `matches` belong to the transcript of the server that was searched.
    @State private var hasLeftSearchedServer = false

    var body: some View {
        TranscriptScroller(player: player, state: transcript?.state, summary: transcript?.summary) { state in
            if recording.hasEncryptedAudio {
                Label("Part of this recording is encrypted and left out.", systemImage: "lock").font(.subheadline)
            }
            if case .ready(let words) = state {
                switch words.again {
                case .queued, .running:
                    TranscriptNote("Your server is making a new transcript. This one stays until it's ready.", systemImage: "clock")
                case .failed:
                    TranscriptNote(
                        "Your server couldn't make a new transcript, so this one stays. You can try again from the More menu.",
                        systemImage: "exclamationmark.triangle", style: .primary
                    )
                case nil:
                    EmptyView()
                }
            }
            SummarySection(summary: transcript?.summary, recording: recording, player: player)
            if let correcting, let corrections = transcript?.corrections {
                UnplacedCorrections(corrections: corrections.unplaced, correcting: correcting, recording: recording, player: player)
            }
            switch state {
            case nil, .loading:
                ProgressView("Opening transcript").frame(maxWidth: .infinity).padding(.top, 40)
            case .ready(let words) where words.segments.isEmpty:
                ContentUnavailableView(
                    "No words found", systemImage: "waveform",
                    description: Text("Your server didn't hear anyone speak. You can still play the recording.")
                )
            case .ready(let words):
                TranscriptLines(transcript: words, recording: recording, player: player, matches: hasLeftSearchedServer ? [] : matches) { asked = $0 }
            case .notReady:
                ContentUnavailableView(
                    "Transcript not ready", systemImage: "clock",
                    description: Text("It appears here when your server finishes it. You can play the recording now.")
                )
            case .failed:
                ContentUnavailableView {
                    Label("Could not transcribe", systemImage: "exclamationmark.triangle")
                } description: {
                    Text("Your server couldn't turn this recording into text. You can still play it.")
                } actions: {
                    if let transcript { TryTranscribingAgain(transcript: transcript) }
                }
            case .unavailable(let error):
                ServerProblem(error: error, title: "Can't get the transcript")
            }
            if transcript?.isMissingTheEnd == true {
                TranscriptNote("The rest isn't transcribed yet. It appears here when your server finishes it.", systemImage: "clock")
                    .padding(.top, 8)
            }
        } controls: {
            controls
        }
        .onChange(of: transcript?.state) { old, new in
            // Said only to someone who was waiting for it.
            guard case .ready(let words) = new else { return }
            if old == .notReady {
                extras.lock.announce("Transcript ready")
            } else if case .ready(let replaced) = old, replaced.isBeingReplaced, !words.isBeingReplaced {
                extras.lock.announce(words.again == nil ? "New transcript ready" : "Could not make a new transcript")
            }
        }
        .offersMore(with: transcript, correct: canCorrect ? { isCorrecting = true } : nil, isHidden: isCorrecting)
        .onChange(of: server.serverID) {
            hasLeftSearchedServer = true
            asked = nil
        }
        // A part was deleted, so nobody may be asked about its words, nor would the number be the same person's.
        // What is open to be corrected can be of that part too.
        .onChange(of: transcript?.saidThrough) { old, new in
            if let old, new.map({ $0 < old }) ?? true {
                asked = nil
                isCorrecting = false
            }
        }
        .sheet(item: $asked) { speaker in
            if let transcript, let people { SpeakerSheet(speaker: speaker, transcript: transcript, people: people) }
        }
        .correctsWords($isCorrecting, with: correcting)
        .task(id: server.isPaired ? server.serverID : nil) {
            let transcript = RecordingTranscript(
                of: recording.key, lastPage: recording.pages.upperBound, connection: server, cache: cache,
                hidden: { [model] in model.hidden }
            )
            self.transcript = transcript
            people = NamedPeople(connection: server)
            correcting = Correcting(transcript)
            isCorrecting = false
        }
        .task(id: transcript.map(Followed.init)) { await transcript?.follow() }
        // Before anybody presses a name, so that the sheet opens with the people in it. Then once more, because
        // another device can have changed them.
        .task(id: NameAsked(speakers: speakers, isAsking: asked != nil)) {
            if !speakers.isEmpty { await people?.refresh() }
        }
        .task(id: transcript?.lastChange) {
            // The list shows a title that was corrected here as soon as somebody goes back to it.
            if let change = transcript?.lastChange {
                await summaries.corrected(recording.key, title: change.title, lastPage: change.lastPage)
            }
        }
    }

    /// What ends one wait for the server and starts the next.
    private struct Followed: Equatable {
        let transcript: ObjectIdentifier
        let timesAskedAgain: Int
        let timesCorrected: Int
        let isOutdated: Bool

        @MainActor init(_ transcript: RecordingTranscript) {
            self.transcript = ObjectIdentifier(transcript)
            timesAskedAgain = transcript.timesAskedAgain
            timesCorrected = transcript.timesCorrected
            isOutdated = transcript.isOutdated
        }
    }

    private struct NameAsked: Equatable {
        let speakers: [Transcript.Speaker]
        let isAsking: Bool
    }

    private var readyTranscript: Transcript? {
        if case .ready(let words) = transcript?.state { words } else { nil }
    }

    private var speakers: [Transcript.Speaker] { readyTranscript?.speakers ?? [] }

    /// Not without words, nor with a server that can't keep corrections.
    private var canCorrect: Bool { readyTranscript?.segments.isEmpty == false && transcript?.corrections != nil }
}

/// What is true of the words on this page, above or below them.
private struct TranscriptNote: View {
    let text: String
    let systemImage: String
    let style: HierarchicalShapeStyle

    init(_ text: String, systemImage: String, style: HierarchicalShapeStyle = .secondary) {
        self.text = text
        self.systemImage = systemImage
        self.style = style
    }

    var body: some View {
        Label(text, systemImage: systemImage).font(.footnote).foregroundStyle(style)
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
