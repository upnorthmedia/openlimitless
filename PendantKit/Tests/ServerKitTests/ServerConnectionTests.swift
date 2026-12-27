import Foundation
import os
import Testing
@testable import ServerKit

// The intent behind these tests is the pairing the app promises: it is remembered, it survives a
// server that is away, and it ends, visibly, when the server refuses this iPhone.

/// The bytes the app would keep in its Keychain.
final class StandInStorage: PairingStorage {
    struct Locked: Error {}

    private struct State {
        var data: Data?
        var isLocked = false
    }

    private let state = OSAllocatedUnfairLock(initialState: State())
    var data: Data? { state.withLock { $0.data } }
    var isLocked: Bool {
        get { state.withLock { $0.isLocked } }
        set { state.withLock { $0.isLocked = newValue } }
    }

    func load() throws -> Data? {
        try state.withLock { if $0.isLocked { throw Locked() } else { $0.data } }
    }

    func save(_ data: Data) throws {
        try state.withLock { if $0.isLocked { throw Locked() } else { $0.data = data } }
    }

    func delete() throws {
        state.withLock { $0.data = nil }
    }
}

@MainActor
struct ServerConnectionTests {
    private let server = StandInServer()
    private let storage = StandInStorage()

    private func open() -> ServerConnection {
        ServerConnection(storage: storage, deviceName: "iPhone", appVersion: "0.1", session: server.session)
    }

    private func link() throws -> PairingLink { PairingLink(address: try server.address, code: "Kx_7-Qw") }

    private func paired() async throws -> ServerConnection {
        try server.answer("POST /v1/pair", 201, example: "pair-response")
        let connection = open()
        try await connection.pair(with: link())
        return connection
    }

    private func answerWithANewName() throws {
        let me = String(decoding: try example("me"), as: UTF8.self).replacing(#""OpenLimitless""#, with: #""Attic recorder""#)
        server.answer("GET /v1/me", .json(200, Data(me.utf8)))
    }

    private func pairing(of connection: ServerConnection) -> ServerConnection.Pairing? {
        if case .paired(let pairing) = connection.state { pairing } else { nil }
    }

    private func token(in data: Data?) -> String? {
        String(data: data ?? Data(), encoding: .utf8)?.contains("p3Vt0b9hQk2nYw7sJxE5dLr8uZc1mAf4gTi6oNqXvBk") == true ? "kept" : nil
    }

    @Test func pairsAndRemembersTheServer() async throws {
        let connection = try await paired()
        #expect(server.requests.first?.json == ["code": "Kx_7-Qw", "device_name": "iPhone", "platform": "ios", "app_version": "0.1"])
        #expect(server.requests.first?.authorization == nil)
        #expect(pairing(of: connection)?.server.name == "OpenLimitless")
        #expect(connection.reach == .reachable)

        // A later launch signs in with the token it was given and picks up the server's new name.
        try answerWithANewName()
        let later = open()
        #expect(pairing(of: later)?.server.name == "OpenLimitless")
        await later.check()
        #expect(server.requests.last?.authorization == "Bearer p3Vt0b9hQk2nYw7sJxE5dLr8uZc1mAf4gTi6oNqXvBk")
        #expect(pairing(of: later)?.server.name == "Attic recorder")
        #expect(pairing(of: open())?.server.name == "Attic recorder")
    }

    @Test func aUsedOrExpiredCodePairsNothing() async throws {
        try server.answer("POST /v1/pair", 401, example: "error-code-invalid")
        let connection = open()
        await #expect(throws: ServerError.codeRefused) { try await connection.pair(with: link()) }
        #expect(connection.state == .notPaired)
        #expect(storage.data == nil)
    }

    @Test func tooManyWrongCodesPairNothing() async throws {
        try server.answer("POST /v1/pair", 429, example: "error-too-many-attempts")
        await #expect(throws: ServerError.tooManyAttempts) { try await open().pair(with: link()) }
    }

    @Test func aFailedPairingKeepsTheOneBefore() async throws {
        let connection = try await paired()
        let before = connection.state
        try server.answer("POST /v1/pair", 401, example: "error-code-invalid")
        await #expect(throws: ServerError.codeRefused) { try await connection.pair(with: link()) }
        #expect(connection.state == before)
        #expect(open().state == before)
    }

    @Test func anUnreachableServerPairsNothing() async throws {
        server.answer("POST /v1/pair", .failure(.timedOut))
        let connection = open()
        await #expect(throws: ServerError.notReachable) { try await connection.pair(with: link()) }
        #expect(connection.state == .notPaired)
    }

    @Test func anUntrustedCertificateIsNotCalledUnreachable() async throws {
        server.answer("POST /v1/pair", .failure(.serverCertificateUntrusted))
        await #expect(throws: ServerError.notSecure) { try await open().pair(with: link()) }
    }

    @Test func aPairingOutlivesAServerThatIsAway() async throws {
        let connection = try await paired()
        let before = connection.state
        server.answer("GET /v1/me", .failure(.cannotConnectToHost))
        await connection.check()
        #expect(connection.reach == .failed(.notReachable))
        #expect(connection.state == before)
        #expect(open().state == before)
    }

    @Test func aServerInTroubleIsNotCalledConnected() async throws {
        let connection = try await paired()
        try server.answer("GET /v1/me", 503, example: "error-unavailable")
        await connection.check()
        let expected = ServerError.refused(
            status: 503, code: "unavailable", message: "The server cannot reach its database. Try again shortly."
        )
        #expect(connection.reach == .failed(expected))
        #expect(pairing(of: connection) != nil)
    }

    @Test func aRevokedTokenClearsThePairingAndSaysSo() async throws {
        let connection = try await paired()
        #expect(token(in: storage.data) == "kept")
        try server.answer("GET /v1/me", 401, example: "error-token-invalid")
        await connection.check()

        for current in [connection, open()] {
            guard case .refused(let pairing) = current.state else {
                Issue.record("Expected refused, got \(current.state)")
                return
            }
            #expect(pairing.server.name == "OpenLimitless")
            await #expect(throws: ServerError.notPaired) { try await current.perform { try await $0.me() } }
        }
        #expect(token(in: storage.data) == nil)
    }

    @Test func aProxysOwn401DoesNotClearThePairing() async throws {
        let connection = try await paired()
        server.answer("GET /v1/me", .json(401, Data("<html>Sign in</html>".utf8)))
        await connection.check()
        #expect(pairing(of: connection) != nil)
        #expect(connection.reach == .failed(.unexpectedAnswer(status: 401)))
    }

    @Test func aLateRefusalOfAnOldTokenLeavesANewPairingAlone() async throws {
        let connection = try await paired()
        let newer = String(decoding: try example("pair-response"), as: UTF8.self).replacing("p3Vt0b9h", with: "n3w0b9hQ")
        server.answer("POST /v1/pair", .json(201, Data(newer.utf8)))
        let newLink = try link()
        await #expect(throws: ServerError.deviceRefused) {
            try await connection.perform { _ in
                try await connection.pair(with: newLink)
                throw ServerError.deviceRefused
            }
        }
        #expect(pairing(of: connection) != nil)
        #expect(pairing(of: open()) != nil)
    }

    /// What Settings says about who gets the words, and the yes it shows. App Review guideline 5.1.1(ii)
    /// asks for a way to take a yes back.
    @Test func keepsWhoGetsTheWordsAndTheYesUntilItIsTakenBackOrThePairingEnds() async throws {
        let connection = try await paired()
        #expect(pairing(of: connection)?.languageModel?.provider == LanguageModel.Provider.none)
        try server.answer("GET /v1/me", example: "me")
        await connection.check()
        connection.allowQuestions(to: "api.openai.com")

        let later = open()
        let kept = try #require(pairing(of: later))
        #expect(kept.languageModel == LanguageModel(provider: .hosted, host: "api.openai.com"))
        #expect(kept.tools?.map(\.name) == ["Claude on my laptop"])
        #expect(kept.questionsHost == "api.openai.com")
        await later.check()
        #expect(pairing(of: later)?.questionsHost == "api.openai.com")

        try later.stopQuestions()
        #expect(pairing(of: later)?.questionsHost == nil)
        #expect(pairing(of: open())?.questionsHost == nil)

        later.allowQuestions(to: "api.openai.com")
        try await later.pair(with: link())
        #expect(pairing(of: later)?.questionsHost == nil)
    }

    /// The yes would count again after a restart, so it must not look taken back.
    @Test func aYesThatCannotBeTakenBackStays() async throws {
        let connection = try await paired()
        connection.allowQuestions(to: "api.openai.com")
        storage.isLocked = true
        #expect(throws: StandInStorage.Locked.self) { try connection.stopQuestions() }
        #expect(pairing(of: connection)?.questionsHost == "api.openai.com")
    }

    /// Upgrading the app must not disconnect anyone.
    @Test func readsAPairingSavedBeforeItHeldWhoGetsTheWords() async throws {
        _ = try await paired()
        var saved = try #require(JSONSerialization.jsonObject(with: storage.data ?? Data()) as? [String: Any])
        for name in ["languageModel", "tools"] { #expect(saved.removeValue(forKey: name) != nil) }
        try storage.save(JSONSerialization.data(withJSONObject: saved))
        #expect(pairing(of: open())?.server.name == "OpenLimitless")
        #expect(pairing(of: open())?.languageModel == nil)
    }

    @Test func disconnectingForgetsEverything() async throws {
        let connection = try await paired()
        try connection.disconnect()
        #expect(connection.state == .notPaired)
        #expect(storage.data == nil)
    }

    /// Bluetooth can start the app after a restart, before the iPhone is first unlocked.
    @Test func aLockedKeychainIsNotTakenForNoPairing() async throws {
        _ = try await paired()
        try answerWithANewName()
        storage.isLocked = true
        let connection = open()
        #expect(connection.state == .unreadable)
        await connection.check()
        #expect(connection.state == .unreadable)

        storage.isLocked = false
        await connection.check()
        #expect(pairing(of: connection)?.server.name == "Attic recorder")
    }

    @Test func aTokenThatCannotBeKeptIsNotCalledPaired() async throws {
        try server.answer("POST /v1/pair", 201, example: "pair-response")
        let connection = open()
        storage.isLocked = true
        await #expect(throws: ServerError.notSaved) { try await connection.pair(with: link()) }
        #expect(pairing(of: connection) == nil)
    }

    @Test func anUnpairedAppMakesNoRequest() async {
        let connection = open()
        await connection.check()
        await #expect(throws: ServerError.notPaired) { try await connection.perform { try await $0.me() } }
        #expect(server.requests.isEmpty)
    }
}
