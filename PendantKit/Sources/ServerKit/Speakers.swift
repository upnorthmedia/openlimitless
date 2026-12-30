import Foundation
import Observation

extension Transcript.Speaker {
    /// "Speaker 1" until somebody gives a name.
    public var name: String { person?.name ?? "Speaker \(number)" }
}

extension Transcript {
    /// Who begins to speak with a line.
    public enum Turn: Hashable, Sendable {
        case speaker(Speaker)
        /// Too little was heard to tell.
        case unknown
    }

    /// Nil when the line goes on with what the one before it says, and when no speaker is known at all,
    /// because then nothing is missing.
    public func turn(startingAt line: Int) -> Turn? {
        guard namesTurns else { return nil }
        let number = segments[line].speaker
        // By number and not by name: each of two speakers with one name can still be told who they are.
        guard line == 0 || number != segments[line - 1].speaker else { return nil }
        return speakers?.first { $0.number == number }.map(Turn.speaker) ?? .unknown
    }

    /// What somebody says from the line their turn starts with until somebody else speaks.
    public func lines(ofTurnAt start: Int) -> [SeenLine] {
        let ids = lineIDs
        return segments.indices[start...].prefix { segments[$0].speaker == segments[start].speaker }.map {
            SeenLine(startMs: ids[$0].startMs, number: ids[$0].number, count: ids[$0].count, text: segments[$0].text)
        }
    }

    func replacing(_ person: Person.ID, with new: Person?) -> Transcript {
        Transcript(
            status: status, language: language, engine: engine, model: model, text: text, again: again,
            segments: segments, speakersStatus: speakersStatus,
            speakers: speakers?.map { $0.person?.id == person ? Speaker(number: $0.number, person: new) : $0 },
            linesNamed: linesNamed
        )
    }
}

/// A line as it was read. The server changes nothing about it once it is another.
public struct SeenLine: Codable, Hashable, Sendable {
    public let startMs: Int
    /// Which it is of the lines that start then, from 1.
    public let number: Int
    /// How many lines start then.
    public let count: Int
    public let text: String
}

extension Person {
    /// What was typed as the server takes it: on one line and at most 100 code points. Nil when nothing is left.
    public static func name(from typed: String) -> String? {
        let words = typed.split { $0.isWhitespace || $0.unicodeScalars.allSatisfy { $0.properties.generalCategory == .control } }
        let name = String(words.joined(separator: " ").unicodeScalars.prefix(100))
        return name.isEmpty ? nil : name
    }
}

/// Everyone who has a name on the server, and which of them uses this app.
@MainActor @Observable
public final class NamedPeople {
    /// By name. Nil until the server has said.
    public private(set) var all: [Person]?
    public private(set) var selfID: Person.ID?

    private let connection: ServerConnection
    private let summaries: RecordingSummaries?
    /// How many times somebody was marked. An answer that was asked for before the last of them would undo it.
    private var marks = 0

    /// - Parameter summaries: what the list of recordings says, which has everybody but whoever is marked.
    public init(connection: ServerConnection, summaries: RecordingSummaries? = nil) {
        self.connection = connection
        self.summaries = summaries
    }

    /// Keeps what it has when the server doesn't answer.
    public func refresh() async {
        let marks = marks, serverID = connection.serverID
        guard let answer = try? await connection.perform({ try await $0.people() }) else { return }
        guard connection.serverID == serverID, self.marks == marks else { return }
        all = answer.people
        selfID = answer.selfId
    }

    /// Marks who uses this app, or nobody for nil. It shows at once, and goes back when the server didn't do it.
    public func markSelf(_ person: Person?) async throws {
        let before = selfID
        selfID = person?.id
        marks += 1
        defer { marks += 1 }
        do {
            try await connection.perform { try await $0.markSelf(person?.id) }
        } catch {
            selfID = before
            throw error
        }
        await summaries?.peopleChanged(without: person?.name)
    }
}
