import Foundation
import Testing
@testable import ServerKit

// The intent behind these tests is the first version's API contract: the app reads every answer
// and writes every request in the shapes of docs/api.

private let pendant: UInt64 = 0xF000_0000_0000_0B52 // Past what a signed 64-bit number or a JSON number holds.

struct ServerClientTests {
    let server = StandInServer()

    private func client() throws -> ServerClient {
        ServerClient(address: try server.address, token: "a-token", session: server.session)
    }

    @Test func readsRecordings() async throws {
        try server.answer("GET /v1/recordings", example: "recordings")
        let answer = try await client().recordings(before: "2026-12-25T00:00:00Z", limit: 2)

        #expect(server.requests.first?.query == "before=2026-12-25T00:00:00Z&limit=2")
        #expect(server.requests.first?.authorization == "Bearer a-token")
        #expect(answer.nextBefore == nil)
        let first = try #require(answer.recordings.first)
        #expect(first.pendantId == pendant)
        #expect(first.storageInstance == 1_733_774_400_123)
        #expect(first.firstPage == 100)
        #expect(first.lastPage == 108)
        #expect(first.startedAt == Date(timeIntervalSince1970: 1_798_124_645))
        #expect(first.durationMs == 11740)
        #expect(first.transcriptStatus == .ready)
        let undated = try #require(answer.recordings.last)
        #expect(undated.startedAt == nil)
        #expect(undated.hasEncryptedAudio)
        #expect(undated.transcriptStatus == .queued)
    }

    @Test func readsWhereTheNextRecordingsStart() async throws {
        server.answer("GET /v1/recordings", .json(200, Data(#"{"restore_id":"r","recordings":[],"next_before":"b2"}"#.utf8)))
        #expect(try await client().recordings().nextBefore == "b2")
    }

    @Test func readsATranscriptWithItsWordTimes() async throws {
        try server.answer("GET /v1/transcript", example: "transcript")
        let answer = try await client().transcript(pendantId: pendant, storageInstance: 7, firstPage: 100)

        #expect(server.requests.first?.query == "first_page=100&pendant_id=17293822569102707538&storage_instance=7")
        #expect(answer.recording.firstPage == 100)
        #expect(answer.transcript.status == .ready)
        #expect(answer.transcript.text?.hasPrefix("Hello from the simulated pendant") == true)
        let segment = try #require(answer.transcript.segments.first)
        #expect(segment.endMs == 4680)
        #expect(segment.words.prefix(3).map(\.text) == ["Hello", "from", "the"])
        #expect(segment.words[1].startMs == 260)
        #expect(segment.words[1].endMs == 520)
        #expect(segment.words[1].probability == 0.96)
    }

    @Test func readsATranscriptThatIsNotReady() async throws {
        let id = "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77"
        try server.answer("GET /v1/recordings/\(id)/transcript", example: "transcript-queued")
        let transcript = try await client().transcript(recordingID: id).transcript
        #expect(transcript.status == .queued)
        #expect(transcript.language == nil)
        #expect(transcript.segments.isEmpty)
    }

    @Test func searchesForExactlyWhatWasTyped() async throws {
        try server.answer("GET /v1/search", example: "search")
        let answer = try await client().search("c++ & dentist", limit: 20)

        #expect(server.requests.first?.query == "limit=20&q=c%2B%2B%20%26%20dentist")
        let result = try #require(answer.results.first)
        #expect(result.snippet.contains("call the dentist"))
        #expect(result.recording.firstPage == 100)
        #expect(result.matches.map(\.startMs) == [8680])
    }

    private let keys = [
        PageKey(
            pendantId: pendant, storageInstance: 1_733_774_400_123, pageIndex: 109,
            sha256: "41bc438c3d26946d991bb9fbf0709b0173eee12d42a491846d1fe77413cfa432"
        ),
        PageKey(
            pendantId: pendant, storageInstance: 1_733_774_400_123, pageIndex: 110,
            sha256: "e61c48fb167d194358e03480e41f9bc5e14c1758637e0a92c85e3128fe04e933"
        ),
    ]

    @Test func asksWhichPagesAreMissing() async throws {
        try server.answer("POST /v1/pages/check", example: "pages-check-response")
        let answer = try await client().checkPages(keys)
        #expect(answer.missing == [1])
        #expect(answer.deleted == [])
        #expect(answer.restoreId == "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10")
        #expect(try server.requests.first?.json == json("pages-check-request"))
    }

    /// A server from before recordings could be deleted names none, and phones get the app's update first.
    @Test func readsWhichPagesAreMissingFromAnOlderServer() async throws {
        let answered = #"{"restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10", "missing": [1]}"#
        server.answer("POST /v1/pages/check", .json(200, Data(answered.utf8)))
        let answer = try await client().checkPages(keys)
        #expect(answer.missing == [1])
        #expect(answer.deleted == nil)
    }

    @Test func uploadsPagesByteForByte() async throws {
        try server.answer("POST /v1/pages", example: "pages-response-refused")
        let bodies = [
            Data([0x08, 0xC8, 0x8D, 0xD5, 0xC4, 0xAA, 0x34, 0x10, 0x01, 0x1A, 0x04, 0x32, 0x02, 0x28, 0x52]),
            Data([0x08, 0xA8, 0xE2, 0xD8, 0xC4, 0xAA, 0x34, 0x10, 0x01, 0x1A, 0x04, 0x32, 0x02, 0x28, 0x52]),
        ]
        let answer = try await client().uploadPages(zip(keys, bodies).map { PageUpload(key: $0, body: $1, session: 1, run: 1) })
        #expect(answer.results.map(\.status) == [.stored, .hashMismatch, .invalid, .deleted])
        #expect(try server.requests.first?.json == json("pages-request"))
    }

    private func json(_ name: String) throws -> NSDictionary? {
        try JSONSerialization.jsonObject(with: example(name)) as? NSDictionary
    }

    @Test(arguments: [
        (404, "error-not-found", ServerError.notFound),
        (413, "error-too-large", .tooLarge),
        (422, "error-invalid-request", .refused(status: 422, code: "invalid_request", message: "body.pages: Field required")),
    ])
    func readsTheServersErrors(status: Int, name: String, expected: ServerError) async throws {
        try server.answer("GET /v1/me", status, example: name)
        await #expect(throws: expected) { try await client().me() }
    }

    @Test(arguments: [
        (502, "<html>Bad gateway</html>", ServerError.notReachable),
        (500, "Internal Server Error", .unexpectedAnswer(status: 500)),
        (200, "<html>Sign in to this Wi-Fi</html>", .unexpectedAnswer(status: 200)),
    ])
    func seesWhenItIsNotTheServerAnswering(status: Int, body: String, expected: ServerError) async throws {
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
        "wordfob://pair?server=https%3A%2F%2Frecorder.example.com%3A8443&code=Kx_7-Qw",
    ])
    func readsTheSamePairingFromTheQRCodeAndTheButton(text: String) throws {
        let link = try PairingLink(text)
        #expect(link.address.url.absoluteString == "https://recorder.example.com:8443")
        #expect(link.code == "Kx_7-Qw")
    }

    @Test func keepsAPathInFrontOfTheServer() throws {
        #expect(try PairingLink("https://example.com/limitless/pair?code=K").address.url.absoluteString == "https://example.com/limitless")
    }

    @Test(arguments: ["https://example.com/menu?code=K", "https://example.com/pair", "wordfob://pair?code=K", "WIFI:S:Home;;", "tel:5551234"])
    func refusesOtherCodes(text: String) {
        #expect(throws: PairingLink.NotAPairingLink()) { try PairingLink(text) }
    }

    @Test(arguments: ["http://recorder.example.com/pair?code=K", "wordfob://pair?server=http%3A%2F%2Frecorder.example.com&code=K"])
    func refusesALinkToPlainHTTP(text: String) {
        #expect(throws: ServerAddress.Problem.notSecure) { try PairingLink(text) }
    }
}
