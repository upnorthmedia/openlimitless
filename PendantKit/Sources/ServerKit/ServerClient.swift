import Foundation
import PendantKit

public enum ServerError: Error, Equatable {
    /// No answer, or a proxy answering that nothing is behind it.
    case notReachable
    /// The connection was refused because it could not be made secure.
    case notSecure
    /// Unknown, used and expired codes are alike.
    case codeRefused
    case tooManyAttempts
    /// The server no longer accepts this iPhone's token.
    case deviceRefused
    case notFound
    case tooLarge
    case refused(status: Int, code: String, message: String)
    /// Not the answer of a Wordfob server.
    case unexpectedAnswer(status: Int)
    case notPaired
    /// The server is too old to say who would get a question, so it isn't sent.
    case doesNotSayWhoGetsWords
    /// The server is too old to name some of a speaker's lines without the others.
    case cannotNameLines
    /// There may be a pairing, but it can't be read now.
    case pairingUnreadable
    /// The pairing worked but could not be kept.
    case notSaved
}

extension ServerError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .notReachable: "Your server didn't answer. Check that it's running and that this iPhone can reach its network."
        case .notSecure: "The connection isn't secure. Check your server's https certificate."
        case .codeRefused: "Your server didn't accept that code. It may be mistyped, already used or expired. Make a new one on the server and try again."
        case .tooManyAttempts: "Too many wrong codes. Make a new one on the server and try again."
        case .deviceRefused: "Your server no longer accepts this iPhone. Connect again with a new code."
        case .notFound: "Your server doesn't have that."
        case .tooLarge: "That was too much to send at once."
        case .refused(_, _, let message): "Your server couldn't do that. It said: \(message)"
        case .unexpectedAnswer(let status) where status >= 500: "Your server had a problem. Check it, then try again."
        case .unexpectedAnswer: "This address didn't answer like a Wordfob server. Check the address."
        case .notPaired: "This iPhone isn't connected to a server."
        case .doesNotSayWhoGetsWords: "Your server is too old to say who gets your words. Upgrade it, then try again."
        case .cannotNameLines: "Your server is too old to name single lines. Upgrade it, then try again."
        case .pairingUnreadable: "The saved connection can't be read right now."
        case .notSaved: "This iPhone couldn't save the connection. Make a new code and try again."
        }
    }
}

/// Talks to one server. Every request the app makes goes through here.
///
/// Throws `ServerError`, or `CancellationError` when the task was cancelled.
public struct ServerClient: Sendable {
    /// The most the server takes in one request.
    public static let maximumPagesPerCheck = 5000
    public static let maximumPagesPerUpload = 256
    public static let maximumUploadBytes = 4 * 1024 * 1024

    public let address: ServerAddress
    private let token: String?
    private let session: URLSession

    public init(address: ServerAddress, token: String? = nil, session: URLSession = .server) {
        self.address = address
        self.token = token
        self.session = session
    }

    public func pair(_ request: PairRequest) async throws -> PairAnswer {
        try await send("POST", "v1/pair", body: JSONEncoder.server.encode(request))
    }

    public func me() async throws -> MeAnswer {
        try await send("GET", "v1/me")
    }

    /// Asks which of these pages the server is missing.
    public func checkPages(_ pages: [PageKey]) async throws -> PagesCheckAnswer {
        try await send("POST", "v1/pages/check", body: JSONEncoder.server.encode(["pages": pages]))
    }

    /// Safe to repeat: a page the server already has is answered as stored.
    public func uploadPages(_ pages: [PageUpload]) async throws -> PagesUploadAnswer {
        try await send(uploadRequest(pages))
    }

    /// The request `uploadPages` makes, for a session that sends it later.
    func uploadRequest(_ pages: [PageUpload]) throws -> URLRequest {
        try request("POST", "v1/pages", body: JSONEncoder.server.encode(["pages": pages]), timeout: 60)
    }

    public func recordings(before: String? = nil, limit: Int? = nil) async throws -> RecordingsAnswer {
        try await send("GET", "v1/recordings", query: ["before": before, "limit": limit.map(String.init)])
    }

    /// Throws `ServerError.notFound` when the server has no transcript for it.
    public func transcript(pendantId: UInt64, storageInstance: UInt64, firstPage: Int) async throws -> TranscriptAnswer {
        try await send("GET", "v1/transcript", query: [
            "pendant_id": String(pendantId), "storage_instance": String(storageInstance), "first_page": String(firstPage),
        ])
    }

    /// Throws `ServerError.notFound` when the server has no transcript for it.
    public func transcript(recordingID: ServerRecording.ID) async throws -> TranscriptAnswer {
        try await send("GET", "v1/recordings/\(recordingID)/transcript")
    }

    /// Writes other words in lines of a transcript. All of them or, when one has changed since it was read, none.
    public func correct(_ lines: [CorrectedLine], in recordingID: ServerRecording.ID) async throws -> CorrectionAnswer {
        try await send("PUT", "v1/recordings/\(recordingID)/lines", body: JSONEncoder.server.encode(["lines": lines]))
    }

    /// Refused when somebody gave it another title since it was read.
    /// - Parameter title: nil for the one the server's model wrote.
    /// - Parameter was: the title that somebody gave it before. Nil if nobody did.
    public func entitle(_ recordingID: ServerRecording.ID, _ title: String?, was: String?) async throws -> CorrectionAnswer {
        try await send("PUT", "v1/recordings/\(recordingID)/title", body: JSONEncoder.server.encode(["was": was, "title": title]))
    }

    /// Forgets a correction that has no place in the transcript.
    public func removeCorrection(_ id: Corrections.Unplaced.ID, from recordingID: ServerRecording.ID) async throws -> CorrectionAnswer {
        try await send("DELETE", "v1/recordings/\(recordingID)/corrections/\(id)")
    }

    /// Has the server transcribe a recording once more, with the engine and the words it knows now.
    /// - Returns: the transcript it has until then.
    public func transcribeAgain(recordingID: ServerRecording.ID) async throws -> TranscriptAnswer {
        try await send("POST", "v1/recordings/\(recordingID)/transcript")
    }

    /// The words the server should know, most important first.
    public func vocabulary() async throws -> VocabularyAnswer {
        try await send("GET", "v1/vocabulary")
    }

    public func replaceVocabulary(with words: [String]) async throws -> VocabularyAnswer {
        try await send("PUT", "v1/vocabulary", body: JSONEncoder.server.encode(["words": words]))
    }

    public func search(_ text: String, limit: Int? = nil) async throws -> SearchAnswer {
        try await send("GET", "v1/search", query: ["q": text, "limit": limit.map(String.init)])
    }

    /// Has the server's language model answer from the transcripts, which can take minutes.
    public func ask(_ question: String) async throws -> AskAnswer {
        // The server gives up a minute earlier, and then says why.
        try await send(request("POST", "v1/ask", body: JSONEncoder.server.encode(["question": question]), timeout: 5 * 60))
    }

    /// What was written about each day, newest first.
    public func recaps(before: String? = nil, limit: Int? = nil) async throws -> RecapsAnswer {
        try await send("GET", "v1/recaps", query: ["before": before, "limit": limit.map(String.init)])
    }

    /// Says who a speaker is. The name of somebody known means that person, and any other adds one.
    public func nameSpeaker(_ number: Int, in recordingID: ServerRecording.ID, _ name: String) async throws -> TranscriptAnswer {
        try await send("PUT", "v1/recordings/\(recordingID)/speakers/\(number)", body: JSONEncoder.server.encode(["name": name]))
    }

    /// Says who said some lines of a transcript. All of them or, when one has changed since it was read, none.
    /// - Parameter name: nil takes the name off them and gives no other.
    public func nameLines(_ lines: [SeenLine], in recordingID: ServerRecording.ID, _ name: String?) async throws -> TranscriptAnswer {
        do {
            return try await send(
                "PUT", "v1/recordings/\(recordingID)/lines/speaker",
                body: JSONEncoder.server.encode(LinesNamed(lines: lines, name: name))
            )
        } catch ServerError.notFound {
            // An older server answers the same for a recording it doesn't have.
            if (try? await transcript(recordingID: recordingID)) != nil { throw ServerError.cannotNameLines }
            throw ServerError.notFound
        }
    }

    public func people() async throws -> PeopleAnswer {
        try await send("GET", "v1/people")
    }

    /// Changes the name in every recording. The server refuses one that somebody else has, as `name_taken`.
    public func renamePerson(_ id: Person.ID, _ name: String) async throws -> Person {
        let answer: PersonAnswer = try await send("PATCH", "v1/people/\(id)", body: JSONEncoder.server.encode(["name": name]))
        return answer.person
    }

    /// Forgets the name and the voice. What they said stays.
    public func removePerson(_ id: Person.ID) async throws {
        _ = try await load(request("DELETE", "v1/people/\(id)"))
    }

    /// Marks who the person using the app is, or nobody for nil.
    public func markSelf(_ id: Person.ID?) async throws {
        _ = try await load(request("PUT", "v1/people/self", body: JSONEncoder.server.encode(["person_id": id])))
    }

    /// Safe to repeat: the same id with the same pages gets the same deletion.
    func delete(_ request: DeletionRequest) async throws -> DeletionAnswer {
        try await send("POST", "v1/deletions", body: JSONEncoder.server.encode(request))
    }

    /// What was deleted, undone or erased since. Throws `ServerError.notFound` when the server is older than that.
    func deletions(after: String?) async throws -> DeletionsAnswer {
        try await send("GET", "v1/deletions", query: ["after": after])
    }

    func undo(_ id: UUID) async throws -> DeletionAnswer {
        try await send("POST", "v1/deletions/\(id.uuidString.lowercased())/undo")
    }

    /// Ends the time to undo it.
    func erase(_ id: UUID) async throws -> DeletionAnswer {
        try await send("POST", "v1/deletions/\(id.uuidString.lowercased())/erase")
    }

    private func send<Answer: Decodable>(
        _ method: String, _ path: String, query: [String: String?] = [:], body: Data? = nil
    ) async throws -> Answer {
        try await send(request(method, path, query: query, body: body))
    }

    private func request(
        _ method: String, _ path: String, query: [String: String?] = [:], body: Data? = nil, timeout: TimeInterval = 15
    ) -> URLRequest {
        var url = URLComponents(url: address.url.appending(path: path), resolvingAgainstBaseURL: false)!
        let items = query.compactMap { name, value in value.map { URLQueryItem(name: name, value: $0) } }
        if !items.isEmpty {
            url.queryItems = items.sorted { $0.name < $1.name }
            // URLComponents leaves "+" alone, and servers read it as a space.
            url.percentEncodedQuery = url.percentEncodedQuery?.replacing("+", with: "%2B")
        }
        var request = URLRequest(url: url.url!, timeoutInterval: timeout)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return request
    }

    private func send<Answer: Decodable>(_ request: URLRequest) async throws -> Answer {
        let (data, response) = try await load(request)
        return try answer(data, response)
    }

    /// Throws the error the server answered with, if it did.
    private func load(_ request: URLRequest) async throws -> (Data, URLResponse) {
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request, delegate: RedirectRefuser.shared)
        } catch let error as URLError {
            throw try Self.failure(for: error)
        }
        try check(data, response)
        return (data, response)
    }

    /// What the server said, or the error it answered with.
    func answer<Answer: Decodable>(_ data: Data, _ response: URLResponse) throws -> Answer {
        let status = try check(data, response)
        do {
            return try JSONDecoder.server.decode(Answer.self, from: data)
        } catch {
            throw ServerError.unexpectedAnswer(status: status)
        }
    }

    @discardableResult
    private func check(_ data: Data, _ response: URLResponse) throws -> Int {
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard 200..<300 ~= status else { throw failure(status: status, data) }
        return status
    }

    private static func failure(for error: URLError) throws -> ServerError {
        switch error.code {
        case .cancelled:
            throw CancellationError()
        case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate,
             .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .appTransportSecurityRequiresSecureConnection:
            return .notSecure
        default:
            return .notReachable
        }
    }

    private func failure(status: Int, _ data: Data) -> ServerError {
        // Only the server's own error shape is believed. A proxy or a Wi-Fi sign-in page answering
        // 401 must not cost the phone its pairing.
        guard let error = try? JSONDecoder.server.decode(ErrorAnswer.self, from: data).error else {
            return [502, 503, 504].contains(status) ? .notReachable : .unexpectedAnswer(status: status)
        }
        return switch status {
        case 401: token == nil ? .codeRefused : .deviceRefused
        case 404: .notFound
        case 413: .tooLarge
        case 429: .tooManyAttempts
        default: .refused(status: status, code: error.code, message: error.message)
        }
    }
}

private struct ErrorAnswer: Decodable {
    struct Detail: Decodable {
        let code: String
        let message: String
    }

    let error: Detail
}

/// The API never redirects, and following one could hand the token or a recording to another address.
private final class RedirectRefuser: NSObject, URLSessionTaskDelegate {
    static let shared = RedirectRefuser()

    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest
    ) async -> URLRequest? {
        nil
    }
}

extension URLSession {
    /// Keeps no cookies and no copy of an answer on disk.
    public static let server = URLSession(configuration: .ephemeral)
}

private struct LinesNamed: Encodable {
    let lines: [SeenLine]
    let name: String?

    private enum CodingKeys: CodingKey { case lines, name }

    func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(lines, forKey: .lines)
        // Also when it is nil, which the server doesn't take for a name that was forgotten.
        try container.encode(name, forKey: .name)
    }
}

extension JSONEncoder {
    static var server: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return encoder
    }
}

extension JSONDecoder {
    static var server: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}
