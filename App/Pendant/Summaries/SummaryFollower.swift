import PendantKit
import ServerKit
import SwiftUI

extension View {
    /// Gives every screen the titles and recaps the server has, kept current while someone looks.
    func followsSummaries(in cache: TranscriptCache = .app) -> some View { modifier(SummaryFollower(cache: cache)) }
}

private struct SummaryFollower: ViewModifier {
    @Environment(ServerConnection.self) private var server
    @Environment(\.scenePhase) private var scenePhase
    @State private var summaries: RecordingSummaries

    init(cache: TranscriptCache) { _summaries = State(initialValue: RecordingSummaries(cache: cache)) }

    private struct Followed: Equatable {
        let serverID: String?
        let isPaired: Bool
        let isLookedAt: Bool
    }

    func body(content: Content) -> some View {
        let followed = Followed(serverID: server.serverID, isPaired: server.isPaired, isLookedAt: scenePhase != .background)
        content
            .environment(summaries)
            .task(id: followed) {
                if followed.isLookedAt { await summaries.follow(server) }
            }
    }
}

/// For what the server's model gave up on. The recordings and their words are there without it.
struct NotWritten: View {
    /// Such as "a summary".
    let what: String

    var body: some View {
        IconColumn {
            Text("Your server couldn't write \(what). Check its model settings, then start it again.").font(.subheadline)
        } icon: {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(.secondary)
        }
    }
}
