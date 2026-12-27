import Foundation

/// What somebody corrected in a recording, besides the words that its lines have now.
public struct Corrections: Codable, Hashable, Sendable {
    /// A correction of an earlier transcript that has no place in this one.
    public struct Unplaced: Codable, Hashable, Identifiable, Sendable {
        public enum Kind: String, Codable, Sendable { case words, title }

        public let id: String
        public let kind: Kind
        /// Where it was said, as in a word's times.
        public let startMs: Int
        public let heard: String
        public let corrected: String
    }

    /// What the server's model called the recording. Nil unless somebody gave it another title.
    public let writtenTitle: String?
    public let unplaced: [Unplaced]
}

/// Other words for one line.
public struct CorrectedLine: Codable, Hashable, Sendable {
    public let startMs: Int
    /// Which it is of the lines that start then, from 1.
    public let number: Int
    /// How many lines start then. The server changes nothing once there are more or fewer.
    public let count: Int
    /// The line as it was read. The server changes nothing when it has other words by now.
    public let was: String
    public let text: String
}

/// Where else the words are wrong that were just corrected in one line.
public struct SameWords: Decodable, Hashable, Sendable {
    public struct Word: Decodable, Hashable, Sendable {
        public let heard: String
        public let corrected: String
    }

    public let words: [Word]
    /// The other lines, with those words corrected.
    public let lines: [CorrectedLine]
}

/// The recording after a change.
public struct CorrectionAnswer: Decodable, Sendable {
    public let opened: TranscriptAnswer
    /// Nil after a change of something other than lines.
    public let sameWords: SameWords?

    private enum CodingKeys: CodingKey { case sameWords }

    public init(from decoder: any Decoder) throws {
        opened = try TranscriptAnswer(from: decoder)
        sameWords = try decoder.container(keyedBy: CodingKeys.self).decodeIfPresent(SameWords.self, forKey: .sameWords)
    }
}

extension Transcript.Segment {
    /// The part of what the server heard that the line has other words for now. Nil unless it was corrected.
    public var misheard: String? {
        guard let heard else { return nil }
        let was = heard.split(whereSeparator: \.isWhitespace), now = text.split(whereSeparator: \.isWhitespace)
        let start = zip(was, now).prefix { $0 == $1 }.count
        let end = zip(was[start...].reversed(), now[start...].reversed()).prefix { $0 == $1 }.count
        let wrong = was[start..<was.count - end]
        // A word that was only missing leaves nothing, so the words beside it say where.
        if wrong.isEmpty { return was[max(start - 1, 0)..<min(start + 1, was.count)].joined(separator: " ") }
        let right = now[start..<now.count - end]
        // A name that is said twice is misheard twice, and naming it once is enough.
        let words = Set(zip(wrong, right).filter { $0 != $1 }.map(Self.bare))
        if wrong.count == right.count, words.count == 1 { return words.first }
        return Self.bare(Substring(wrong.joined(separator: " ")), insteadOf: Substring(right.joined(separator: " ")))
    }

    /// Without the signs around it, unless those are what changed.
    private static func bare(_ wrong: Substring, insteadOf right: Substring) -> String {
        var part = wrong, instead = right
        while part.count > 1, let sign = part.first, sign.isSign, sign == instead.first {
            part.removeFirst()
            instead.removeFirst()
        }
        while part.count > 1, let sign = part.last, sign.isSign, sign == instead.last {
            part.removeLast()
            instead.removeLast()
        }
        return String(part)
    }

    /// Where a word sits in `text`, without the signs around it.
    public func spelling(ofWord index: Int) -> Range<String.Index>? {
        guard words.indices.contains(index), let range = wordRanges[index] else { return nil }
        guard let first = text[range].firstIndex(where: { !$0.isSign }), let last = text[range].lastIndex(where: { !$0.isSign })
        else { return range }
        return first..<text.index(after: last)
    }
}

extension Character {
    fileprivate var isSign: Bool { isPunctuation || isSymbol }
}
