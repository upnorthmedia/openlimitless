import Foundation

// The shapes of the server's API. Property names follow its JSON through snake case conversion.

public struct ServerInfo: Codable, Hashable, Sendable {
    public let id: String
    public let name: String
    /// Changes when the server is restored from a backup, which may have lost pages it had confirmed.
    public let restoreId: String
    public let version: String
}

public struct ServerDevice: Codable, Hashable, Sendable {
    public let id: String
    public let name: String
}

public struct ServerOwner: Codable, Hashable, Sendable {
    public let id: String
    public let name: String
}

/// Who is sent the words of every transcript, and of a question with the lines that may answer it.
public struct LanguageModel: Codable, Hashable, Sendable {
    public enum Provider: String, Codable, Sendable {
        case none
        /// It runs at a private address.
        case local
        /// It is a company's.
        case hosted
    }

    public let provider: Provider
    /// The company's host name, such as `api.openai.com`. Only with `hosted`.
    public let host: String?
}

/// A program, such as Claude, that has a token and can read every transcript.
public struct ServerTool: Codable, Hashable, Sendable {
    public let name: String
}

// MARK: - Pairing

public struct PairRequest: Encodable, Sendable {
    public let code: String
    public let deviceName: String
    public let platform: String
    public let appVersion: String

    public init(code: String, deviceName: String, platform: String, appVersion: String) {
        self.code = code
        self.deviceName = deviceName
        self.platform = platform
        self.appVersion = appVersion
    }
}

public struct PairAnswer: Decodable, Sendable {
    public let token: String
    public let device: ServerDevice
    public let owner: ServerOwner
    public let server: ServerInfo
    /// Nil from a server that is too old to say, as `tools` is.
    public let languageModel: LanguageModel?
    public let tools: [ServerTool]?
}

public struct MeAnswer: Decodable, Sendable {
    public let device: ServerDevice
    public let owner: ServerOwner
    public let server: ServerInfo
    /// Nil from a server that is too old to say, as `tools` is.
    public let languageModel: LanguageModel?
    public let tools: [ServerTool]?
}

// MARK: - Pages

/// Which bytes a page holds and where they came from.
public struct PageKey: Hashable, Sendable {
    public let pendantId: UInt64
    public let storageInstance: UInt64
    public let pageIndex: Int
    /// 64 lowercase hexadecimal digits.
    public let sha256: String

    public init(pendantId: UInt64, storageInstance: UInt64, pageIndex: Int, sha256: String) {
        self.pendantId = pendantId
        self.storageInstance = storageInstance
        self.pageIndex = pageIndex
        self.sha256 = sha256
    }
}

public struct PageUpload: Hashable, Sendable {
    public let key: PageKey
    /// Exactly as the pendant sent it.
    public let body: Data
    public let session: Int
    public let run: Int

    public init(key: PageKey, body: Data, session: Int, run: Int) {
        self.key = key
        self.body = body
        self.session = session
        self.run = run
    }
}

extension PageKey: Encodable {
    enum CodingKeys: CodingKey { case pendantId, storageInstance, pageIndex, sha256 }

    // 64-bit ids travel as decimal strings: JSON numbers lose precision past 2^53.
    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(String(pendantId), forKey: .pendantId)
        try container.encode(String(storageInstance), forKey: .storageInstance)
        try container.encode(pageIndex, forKey: .pageIndex)
        try container.encode(sha256, forKey: .sha256)
    }
}

extension PageUpload: Encodable {
    enum CodingKeys: CodingKey { case body, session, run }

    public func encode(to encoder: any Encoder) throws {
        try key.encode(to: encoder)
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(body, forKey: .body)
        try container.encode(session, forKey: .session)
        try container.encode(run, forKey: .run)
    }
}

public struct PagesCheckAnswer: Decodable, Sendable {
    public let restoreId: String
    /// Positions in the request of the pages the server does not have.
    public let missing: [Int]
    /// Positions of the pages of deleted recordings. The server does not keep them and does not want them.
    /// Nil from a server that is older than the list of deletions.
    public let deleted: [Int]?
}

public struct PagesUploadAnswer: Decodable, Sendable {
    public enum Status: String, Decodable, Sendable {
        /// These exact bytes are committed under this key, new or already there.
        case stored
        case hashMismatch = "hash_mismatch"
        case invalid
        /// The page belongs to a deleted recording, so it was not stored.
        case deleted
    }

    public struct Result: Decodable, Sendable {
        public let status: Status
    }

    public let restoreId: String
    /// One for each page, in the order they were sent.
    public let results: [Result]
}

// MARK: - Recordings and transcripts

public enum TranscriptStatus: String, Codable, Sendable {
    case none, queued, running, ready, failed
}

/// A recording as the server worked it out. The phone's copy of it has the same pendant,
/// storage instance and first page.
public struct ServerRecording: Codable, Identifiable, Hashable, Sendable {
    public let id: String
    public let pendantId: UInt64
    public let storageInstance: UInt64
    public let firstPage: Int
    public let lastPage: Int
    /// Nil when the pendant did not know the time.
    public let startedAt: Date?
    public let durationMs: Int
    public let hasEncryptedAudio: Bool
    public let transcriptStatus: TranscriptStatus
    /// Whether any words were heard in it. Nil until its transcript is ready, and from a server that doesn't say.
    public let hasWords: Bool?
    /// What it is about, in a few words. Nil until its summary is ready.
    public let title: String?
    /// Who else spoke, by the names the owner gave them, whoever said most first. Only in the list of recordings,
    /// and nil from a server that doesn't say.
    public let people: [String]?

    enum CodingKeys: CodingKey {
        case id, pendantId, storageInstance, firstPage, lastPage, startedAt, durationMs, hasEncryptedAudio, transcriptStatus, hasWords, title
        case people
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        func decimal(_ key: CodingKeys) throws -> UInt64 {
            guard let value = UInt64(try container.decode(String.self, forKey: key)) else {
                throw DecodingError.dataCorruptedError(forKey: key, in: container, debugDescription: "Not a decimal 64-bit id")
            }
            return value
        }
        id = try container.decode(String.self, forKey: .id)
        pendantId = try decimal(.pendantId)
        storageInstance = try decimal(.storageInstance)
        firstPage = try container.decode(Int.self, forKey: .firstPage)
        lastPage = try container.decode(Int.self, forKey: .lastPage)
        startedAt = try container.decodeIfPresent(Date.self, forKey: .startedAt)
        durationMs = try container.decode(Int.self, forKey: .durationMs)
        hasEncryptedAudio = try container.decode(Bool.self, forKey: .hasEncryptedAudio)
        transcriptStatus = try container.decode(TranscriptStatus.self, forKey: .transcriptStatus)
        hasWords = try container.decodeIfPresent(Bool.self, forKey: .hasWords)
        title = try container.decodeIfPresent(String.self, forKey: .title)
        people = try container.decodeIfPresent([String].self, forKey: .people)
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id, forKey: .id)
        try container.encode(String(pendantId), forKey: .pendantId)
        try container.encode(String(storageInstance), forKey: .storageInstance)
        try container.encode(firstPage, forKey: .firstPage)
        try container.encode(lastPage, forKey: .lastPage)
        try container.encode(startedAt, forKey: .startedAt)
        try container.encode(durationMs, forKey: .durationMs)
        try container.encode(hasEncryptedAudio, forKey: .hasEncryptedAudio)
        try container.encode(transcriptStatus, forKey: .transcriptStatus)
        try container.encode(hasWords, forKey: .hasWords)
        try container.encode(title, forKey: .title)
        try container.encodeIfPresent(people, forKey: .people)
    }
}

extension ServerRecording {
    /// When something in a recording that isn't on this iPhone was said. Without the time the server gives,
    /// nothing says how long the pauses were that the pendant skipped, so it is too early by those before it.
    public func date(at milliseconds: Int, saidAt: Date?) -> Date? {
        saidAt ?? startedAt?.addingTimeInterval(Double(milliseconds) / 1000)
    }
}

public struct RecordingsAnswer: Decodable, Sendable {
    public let recordings: [ServerRecording]
    /// Pass this as `before` for the next page. Nil on the last one.
    public let nextBefore: String?
}

/// Times are milliseconds into the recording's audio: its Opus packets in page order, 20 ms each.
public struct Transcript: Codable, Hashable, Sendable {
    public struct Segment: Codable, Hashable, Sendable {
        public let startMs: Int
        public let endMs: Int
        public let text: String
        public let words: [Word]
        /// What the server heard, once somebody corrected the line. Always nil from a server older than that.
        public let heard: String?
        /// A `number` in `speakers`. Nil until they are known, and when too little was heard to tell.
        public let speaker: Int?
    }

    public struct Word: Codable, Hashable, Sendable {
        public let text: String
        public let startMs: Int
        public let endMs: Int
        /// How sure the engine was, from 0 to 1.
        public let probability: Double

        enum CodingKeys: String, CodingKey {
            case text = "w", startMs = "s", endMs = "e", probability = "p"
        }
    }

    /// What became of asking the server to transcribe the recording once more.
    public enum Again: String, Codable, Sendable {
        /// A new transcript is on its way, and this one stays until then.
        case queued, running
        /// There is no new one, so this one stays.
        case failed
    }

    /// A voice in this recording. Two of them can be the same person.
    public struct Speaker: Codable, Hashable, Sendable {
        /// Counts within the recording, from 1.
        public let number: Int
        /// Nil until somebody names this voice.
        public let person: Person?
    }

    public enum SpeakersStatus: String, Codable, Sendable { case none, queued, ready, failed }

    public let status: TranscriptStatus
    // Nil until the transcript is ready.
    public let language: String?
    public let engine: String?
    public let model: String?
    public let text: String?
    /// Nil when nobody asked, when this is the new one, and from a server older than that.
    public let again: Again?
    public let segments: [Segment]
    // Nil from a server, or in a saved copy, that is older than these.
    public let speakersStatus: SpeakersStatus?
    /// In the order they first speak.
    public let speakers: [Speaker]?
    /// Whether the owner has said of single lines who said them. When they took every name off, `speakers` is empty
    /// again. Nil from a server, or in a saved copy, that is older than that.
    public let linesNamed: Bool?

    /// Whether it says who speaks.
    public var namesTurns: Bool { speakers?.isEmpty == false || linesNamed == true }

    public var isBeingReplaced: Bool { again == .queued || again == .running }
}

/// Somebody whose voice was given a name.
public struct Person: Codable, Identifiable, Hashable, Sendable {
    public let id: String
    public let name: String
}

public struct PeopleAnswer: Decodable, Sendable {
    /// By name.
    public let people: [Person]
    /// Who is marked as the person using the app.
    public let selfId: Person.ID?
}

struct PersonAnswer: Decodable, Sendable {
    let person: Person
}

public struct TranscriptAnswer: Decodable, Sendable {
    public let recording: ServerRecording
    public let transcript: Transcript
    /// Nil until the transcript is ready, and while nobody has chosen a model to write it.
    public let summary: Summary?
    /// Nil from a server that is too old to correct anything.
    public let corrections: Corrections?
}

/// What the model the server's owner chose wrote about a recording. It can be wrong.
public struct Summary: Codable, Hashable, Sendable {
    public enum Status: String, Codable, Sendable { case queued, running, ready, failed }

    public struct ActionItem: Codable, Hashable, Sendable {
        public let text: String
        /// Where it was said, as in a word's times.
        public let startMs: Int
        public let endMs: Int
    }

    /// Where a long recording turns to something else.
    public struct Chapter: Codable, Hashable, Sendable {
        public let title: String
        public let startMs: Int
    }

    public let status: Status
    /// Nil until ready, and when nothing was said.
    public let title: String?
    public let summary: String?
    /// In the order they were said.
    public let actionItems: [ActionItem]
    /// In order. Empty for a short recording, and nil from a server that is older than chapters.
    public let chapters: [Chapter]?
}

/// What happened on one of the server's days.
public struct Recap: Codable, Hashable, Sendable {
    public enum Status: String, Codable, Sendable { case queued, ready, failed }

    public struct ActionItem: Codable, Hashable, Sendable {
        public let recordingId: ServerRecording.ID
        public let text: String
        public let startMs: Int
        public let endMs: Int
        /// When it was said. Nil from a server older than that, and when the recording's date is unknown.
        public let saidAt: Date?
    }

    /// Such as "2026-12-24", so days sort as their names do.
    public let day: String
    /// Queued once the day's recordings have changed. The older text is still given then.
    public let status: Status
    public let text: String?
    /// Those that have a summary, earliest first.
    public let recordings: [ServerRecording]
    /// In the order they were said.
    public let actionItems: [ActionItem]
}

public struct RecapsAnswer: Decodable, Sendable {
    /// Newest first.
    public let recaps: [Recap]
    /// Pass this as `before` for older days. Nil at the end.
    public let nextBefore: String?
}

public struct VocabularyAnswer: Decodable, Sendable {
    public let words: [String]
}

public struct SearchAnswer: Decodable, Sendable {
    public struct Result: Decodable, Hashable, Sendable {
        public let recording: ServerRecording
        public let snippet: String
        public let matches: [Match]
        /// The one word that isn't in the transcript, in a partial result. Nil in any other.
        public let missingWord: String?
    }

    public struct Match: Decodable, Hashable, Sendable {
        public let startMs: Int
        public let endMs: Int
        /// As in a recap's action item.
        public let saidAt: Date?
        public let text: String
    }

    public let query: String
    /// Whether the server can answer questions. Nil from a server older than that.
    public let canAsk: Bool?
    public let results: [Result]
    /// Recordings that lack one of the words, when `results` is empty. Nil from a server older than that.
    public let partialResults: [Result]?
}

public struct AskAnswer: Decodable, Sendable {
    /// One sentence of the answer.
    public struct Claim: Decodable, Hashable, Sendable {
        public let text: String
        /// Where it was said. Never empty.
        public let citations: [Citation]
    }

    public struct Citation: Decodable, Hashable, Sendable {
        public let recording: ServerRecording
        /// The time of the words the claim is based on, and the whole line they are in.
        public let match: SearchAnswer.Match
    }

    /// What the server has to say about how it looked, for people. It comes with and without an answer.
    public let notice: String?
    /// Empty when nothing that was said answers the question.
    public let claims: [Claim]
}
