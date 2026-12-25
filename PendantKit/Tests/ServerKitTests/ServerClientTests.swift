import Foundation
import Testing
@testable import ServerKit

// The intent behind these tests is the first version's API contract: the app reads every answer
// and writes every request in the shapes the server was built to.

private let pendant: UInt64 = 0xF000_0000_0000_0B52 // Past what a signed 64-bit number or a JSON number holds.

struct ServerClientTests {
    let server = StandInServer()

    private func client() throws -> ServerClient {
        ServerClient(address: try server.address, token: "a-token", session: server.session)
    }

    @Test func readsRecordings() async throws {
        try server.answer("GET /v1/recordings", example: "recordings")
        let answer = try await client().recordings(before: "2026-12-24T00:00:00Z", limit: 2)

        #expect(server.requests.first?.query == "before=2026-12-24T00:00:00Z&limit=2")
        #expect(server.requests.first?.authorization == "Bearer a-token")
        #expect(answer.nextBefore == "2026-12-22T09:00:00Z")
        let first = try #require(answer.recordings.first)
        #expect(first.pendantId == pendant)
        #expect(first.storageInstance == 1_733_774_400_123)
        #expect(first.firstPage == 48980)
        #expect(first.lastPage == 49052)
        #expect(first.startedAt == Date(timeIntervalSince1970: 1_798_038_245.25))
        #expect(first.durationMs == 176_100)
        #expect(first.transcriptStatus == .ready)
        let undated = try #require(answer.recordings.last)
        #expect(undated.startedAt == nil)
        #expect(undated.hasEncryptedAudio)
        #expect(undated.transcriptStatus == .queued)
    }

    @Test func readsATranscriptWithItsWordTimes() async throws {
        try server.answer("GET /v1/transcript", example: "transcript")
        let answer = try await client().transcript(pendantId: pendant, storageInstance: 7, firstPage: 48980)

        #expect(server.requests.first?.query == "first_page=48980&pendant_id=17293822569102707538&storage_instance=7")
        #expect(answer.recording.startedAt == Date(timeIntervalSince1970: 1_798_038_245))
        #expect(answer.transcript.status == .ready)
        #expect(answer.transcript.text == "Call the dentist on Monday.")
        let words = try #require(answer.transcript.segments.first).words
        #expect(words.map(\.text) == ["Call", "the", "dentist", "on", "Monday."])
        #expect(words[2].startMs == 880)
        #expect(words[2].endMs == 1420)
        #expect(words[2].probability == 0.97)
    }

    @Test func readsATranscriptByRecording() async throws {
        try server.answer("GET /v1/recordings/71d8f3f2/transcript", example: "transcript")
        #expect(try await client().transcript(recordingID: "71d8f3f2").transcript.language == "en")
    }

    @Test func searchesForExactlyWhatWasTyped() async throws {
        try server.answer("GET /v1/search", example: "search")
        let answer = try await client().search("c++ & dentist", limit: 20)

        #expect(server.requests.first?.query == "limit=20&q=c%2B%2B%20%26%20dentist")
        let result = try #require(answer.results.first)
        #expect(result.snippet == "Call the dentist on Monday.")
        #expect(result.recording.firstPage == 48980)
        #expect(result.matches.map(\.startMs) == [880])
    }

    @Test func asksWhichPagesAreMissing() async throws {
        try server.answer("POST /v1/pages/check", example: "pages-check")
        let page = PageKey(pendantId: pendant, storageInstance: 7, pageIndex: 3935, sha256: "ab12")
        let answer = try await client().checkPages([page])

        #expect(answer.missing == [1])
        #expect(answer.restoreId == "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10")
        #expect(server.requests.first?.json == ["pages": [
            ["pendant_id": "17293822569102707538", "storage_instance": "7", "page_index": 3935, "sha256": "ab12"],
        ]])
    }

    @Test func uploadsPagesByteForByte() async throws {
        try server.answer("POST /v1/pages", example: "pages-upload")
        let key = PageKey(pendantId: pendant, storageInstance: 7, pageIndex: 3935, sha256: "ab12")
        let answer = try await client().uploadPages([PageUpload(key: key, body: Data([0xFF, 0x00, 0xFE]), session: 2, run: 1)])

        #expect(answer.results.map(\.status) == [.stored, .hashMismatch, .invalid])
        #expect(server.requests.first?.json == ["pages": [[
            "pendant_id": "17293822569102707538", "storage_instance": "7", "page_index": 3935, "sha256": "ab12",
            "body": "/wD+", "session": 2, "run": 1,
        ] as NSDictionary]])
    }

    @Test(arguments: [
        (404, #"{"error":{"code":"not_found","message":"No transcript."}}"#, ServerError.notFound),
        (413, #"{"error":{"code":"too_large","message":"Too large."}}"#, .tooLarge),
        (400, #"{"error":{"code":"bad_request","message":"No pages."}}"#, .refused(status: 400, code: "bad_request", message: "No pages.")),
        (502, "<html>Bad gateway</html>", .notReachable),
        (500, "Internal Server Error", .unexpectedAnswer(status: 500)),
        (200, "<html>Sign in to this Wi-Fi</html>", .unexpectedAnswer(status: 200)),
    ])
    func namesWhatWentWrong(status: Int, body: String, expected: ServerError) async throws {
        server.answer("GET /v1/me", .json(status, Data(body.utf8)))
        await #expect(throws: expected) { try await client().me() }
    }

    @Test func neverCarriesTheTokenToAnotherAddress() async throws {
        let other = StandInServer()
        try other.answer("GET /v1/me", example: "me")
        server.answer("GET /v1/me", .redirect(to: "https://\(other.host)/v1/me"))
        await #expect(throws: ServerError.unexpectedAnswer(status: 307)) { try await client().me() }
        #expect(other.requests.isEmpty)
    }
}

/// Plain http is refused except to this computer in debug builds, and all three ways to pair
/// read the same address and code.
struct PairingLinkTests {
    @Test(arguments: [
        ("recorder.tail1234.ts.net", "https://recorder.tail1234.ts.net"),
        ("  HTTPS://Recorder.Example.com:8443/ ", "https://recorder.example.com:8443"),
        ("https://example.com/limitless/", "https://example.com/limitless"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
    ])
    func readsATypedAddress(text: String, expected: String) throws {
        #expect(try ServerAddress(text, allowsLocalHTTP: true).url.absoluteString == expected)
    }

    @Test(arguments: ["http://recorder.example.com", "http://192.168.1.20:8080", "http://localhost.example.com"])
    func refusesPlainHTTP(text: String) {
        #expect(throws: ServerAddress.Problem.notSecure) { try ServerAddress(text, allowsLocalHTTP: true) }
    }

    @Test func refusesPlainHTTPToThisComputerInReleaseBuilds() {
        #expect(throws: ServerAddress.Problem.notSecure) { try ServerAddress("http://localhost:8080", allowsLocalHTTP: false) }
    }

    @Test(arguments: ["", "my server", "ftp://example.com", "https://", "https://me:secret@example.com"])
    func refusesWhatIsNotAnAddress(text: String) {
        #expect(throws: ServerAddress.Problem.notAnAddress) { try ServerAddress(text, allowsLocalHTTP: true) }
    }

    @Test(arguments: [
        "https://recorder.example.com:8443/pair?code=Kx_7-Qw",
        "openlimitless://pair?server=https%3A%2F%2Frecorder.example.com%3A8443&code=Kx_7-Qw",
    ])
    func readsTheSamePairingFromTheQRCodeAndTheButton(text: String) throws {
        let link = try PairingLink(text)
        #expect(link.address.url.absoluteString == "https://recorder.example.com:8443")
        #expect(link.code == "Kx_7-Qw")
    }

    @Test func keepsAPathInFrontOfTheServer() throws {
        #expect(try PairingLink("https://example.com/limitless/pair?code=K").address.url.absoluteString == "https://example.com/limitless")
    }

    @Test(arguments: ["https://example.com/menu?code=K", "https://example.com/pair", "openlimitless://pair?code=K", "WIFI:S:Home;;", "tel:5551234"])
    func refusesOtherCodes(text: String) {
        #expect(throws: PairingLink.NotAPairingLink()) { try PairingLink(text) }
    }

    @Test(arguments: ["http://recorder.example.com/pair?code=K", "openlimitless://pair?server=http%3A%2F%2Frecorder.example.com&code=K"])
    func refusesALinkToPlainHTTP(text: String) {
        #expect(throws: ServerAddress.Problem.notSecure) { try PairingLink(text) }
    }
}
