import Foundation
import os
import Testing
@testable import ServerKit

/// The intent is that a person can see, add and remove the words the server should know from the
/// iPhone. docs/transcription.md says what the list is for and what fits in it.
@MainActor
struct WordListTests {
    private let server = StandInServer()

    /// The server's list, which its own command changes too.
    private final class Kept: Sendable {
        private let words: OSAllocatedUnfairLock<[String]>
        init(_ words: [String]) { self.words = OSAllocatedUnfairLock(initialState: words) }

        var now: [String] {
            get { words.withLock { $0 } }
            set { words.withLock { $0 = newValue } }
        }

        var answer: StandInServer.Answer {
            .json(200, try! JSONSerialization.data(withJSONObject: ["restore_id": "r", "words": now]))
        }
    }

    private func pairedConnection(keeping kept: Kept) async throws -> ServerConnection {
        try server.answer("POST /v1/pair", 201, example: "pair-response")
        server.answer("GET /v1/vocabulary", .reply { _ in kept.answer })
        server.answer("PUT /v1/vocabulary", .reply { request in
            kept.now = request.json?["words"] as? [String] ?? []
            return kept.answer
        })
        let connection = ServerConnection(storage: StandInStorage(), deviceName: "iPhone", appVersion: "0.1", session: server.session)
        try await connection.pair(with: PairingLink(address: server.address, code: "Kx_7-Qw"))
        return connection
    }

    @Test func readsAndWritesTheListInTheServersShapes() async throws {
        let connection = try await pairedConnection(keeping: Kept([]))
        try server.answer("GET /v1/vocabulary", example: "vocabulary")
        let list = WordList(connection: connection)
        await list.load()
        #expect(list.state == .ready(["Tavrin", "Oskeva Lane", "Kubernetes"]))

        server.answer("GET /v1/vocabulary", Kept(["Tavrin", "Oskeva Lane"]).answer)
        #expect(try await list.add(" Kubernetes\n"))
        let sent = try #require(server.requests.last)
        #expect(sent.line == "PUT /v1/vocabulary")
        #expect(try sent.json == JSONSerialization.jsonObject(with: example("vocabulary-request")) as? NSDictionary)
    }

    /// The server's own command may have changed the list since the page opened.
    @Test func keepsAWordThatWasAddedOnTheServerMeanwhile() async throws {
        let kept = Kept(["Tavrin", "Kubernetes"])
        let list = WordList(connection: try await pairedConnection(keeping: kept))
        await list.load()
        kept.now.append("Oskeva Lane")
        #expect(try await list.add("Kofi"))
        #expect(kept.now == ["Tavrin", "Kubernetes", "Oskeva Lane", "Kofi"])
        try await list.remove("Kubernetes")
        #expect(kept.now == ["Tavrin", "Oskeva Lane", "Kofi"])
        #expect(list.state == .ready(kept.now))
    }

    /// Each save replaces the whole list, so of two at once the later would bring back what the earlier took off.
    @Test func removesSeveralWordsInQuickSuccession() async throws {
        let kept = Kept(["Tavrin", "Oskeva Lane", "Kubernetes"])
        let list = WordList(connection: try await pairedConnection(keeping: kept))
        await list.load()
        async let first: Void = list.remove("Tavrin")
        async let second: Void = list.remove("Kubernetes")
        _ = try await (first, second)
        #expect(kept.now == ["Oskeva Lane"])
        #expect(list.state == .ready(["Oskeva Lane"]))
    }

    @Test func showsAWordAgainThatTheServerDidNotRemove() async throws {
        let list = WordList(connection: try await pairedConnection(keeping: Kept(["Tavrin", "Kubernetes"])))
        await list.load()
        let answered = DispatchSemaphore(value: 0)
        server.answer("GET /v1/vocabulary", .held(answered, 503, Data()))
        let removing = Task { try await list.remove("Tavrin") }
        // It leaves the screen before the server has answered.
        for _ in 0..<500 where list.state != .ready(["Kubernetes"]) { try await Task.sleep(for: .milliseconds(10)) }
        #expect(list.state == .ready(["Kubernetes"]))
        answered.signal()
        await #expect(throws: ServerError.notReachable) { try await removing.value }
        #expect(list.state == .ready(["Tavrin", "Kubernetes"]))
    }

    /// The server refuses a list of 41, and other people's words must not make room for a new one.
    @Test func addsNothingToAFullList() async throws {
        let full = (1...40).map { "Name \($0)" }
        let kept = Kept(Array(full.dropLast()))
        let list = WordList(connection: try await pairedConnection(keeping: kept))
        await list.load()
        kept.now = full
        #expect(try await !list.add("Tavrin"))
        #expect(kept.now == full)
        #expect(list.state == .ready(full))
        #expect(!server.requests.contains { $0.line == "PUT /v1/vocabulary" })
    }

    @Test func opensOnceTheServerIsBack() async throws {
        let kept = Kept(["Tavrin"])
        let connection = try await pairedConnection(keeping: kept)
        server.answer("GET /v1/vocabulary", .failure(.cannotConnectToHost))
        let list = WordList(connection: connection, retryDelay: .milliseconds(10))
        let loading = Task { await list.load() }
        for _ in 0..<500 where list.state == .loading { try await Task.sleep(for: .milliseconds(10)) }
        #expect(list.state == .unavailable(.notReachable))
        server.answer("GET /v1/vocabulary", kept.answer)
        await loading.value
        #expect(list.state == .ready(["Tavrin"]))
    }
}
