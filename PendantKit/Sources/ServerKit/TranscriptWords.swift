import Foundation
import RegexBuilder

extension Transcript {
    /// Tells a line from all others: by when it starts, and by which it is of those that start then.
    public struct LineID: Hashable, Sendable {
        let startMs: Int
        let number: Int
        let count: Int
    }

    /// In the order of the lines.
    public var lineIDs: [LineID] {
        let counts = segments.reduce(into: [:]) { $0[$1.startMs, default: 0] += 1 }
        var passed: [Int: Int] = [:]
        return segments.map { line in
            passed[line.startMs, default: 0] += 1
            return LineID(startMs: line.startMs, number: passed[line.startMs]!, count: counts[line.startMs]!)
        }
    }

    /// The line being said at a time. Of people who talk at once it is who began last, for as long as that line goes
    /// on. A pause belongs to the line that ended before it.
    public func line(at milliseconds: Int) -> Int? {
        var found: Int?, last = 0
        for line in segments.indices {
            let startMs = segments[line].startMs, endMs = segments[line].endMs
            guard startMs <= milliseconds else { break }
            // A line without length still is at a moment.
            if milliseconds >= max(endMs, startMs + 1), endMs < last { continue }
            (found, last) = (line, endMs)
        }
        return found
    }

    /// For each line, the matches that are in it. A match says when something was said, so of lines at the same time
    /// it is in those that say it. Where the words are others by now, the time is all there is.
    public func byLine(_ matches: [SearchAnswer.Match]) -> [[SearchAnswer.Match]] {
        var found = segments.map { _ in [SearchAnswer.Match]() }
        for match in matches {
            // A word without length can be at either end.
            let then = segments.indices.filter { segments[$0].startMs <= match.endMs && match.startMs <= segments[$0].endMs }
            let saying = then.filter { segments[$0].says(match) }
            for line in saying.isEmpty ? then : saying { found[line].append(match) }
        }
        return found
    }
}

extension Transcript.Segment {
    /// The word being said at a time, or nil in a pause.
    public func word(at milliseconds: Int) -> Int? {
        guard let index = words.lastIndex(where: { $0.startMs <= milliseconds }) else { return nil }
        // Engines sometimes give a short word no length. It still has to be markable.
        return milliseconds < max(words[index].endMs, words[index].startMs + 1) ? index : nil
    }

    /// Where each word sits in `text`, nil for one that isn't there. Looking them up keeps the
    /// text's own spacing, which languages such as Japanese don't have.
    public var wordRanges: [Range<String.Index>?] {
        var cursor = text.startIndex
        return words.map { word in
            let spelled = word.text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !spelled.isEmpty, let range = text.range(of: spelled, range: cursor..<text.endIndex) else { return nil }
            cursor = range.upperBound
            return range
        }
    }

    /// A match has one word, or all of the lines that somebody's words are in.
    fileprivate func says(_ match: SearchAnswer.Match) -> Bool {
        match.text.contains(text.trimmingCharacters(in: .whitespacesAndNewlines))
            || words.contains { $0.text == match.text && $0.isPart(of: match) }
    }

    /// A match is one word, or the whole segment when it was found by its meaning.
    public func isPart(_ word: Transcript.Word, of match: SearchAnswer.Match) -> Bool {
        (startMs == match.startMs && endMs == match.endMs) || word.isPart(of: match)
    }
}

extension Transcript.Word {
    fileprivate func isPart(of match: SearchAnswer.Match) -> Bool {
        // A word without length overlaps nothing, and the next one can start at the same time.
        (startMs == match.startMs && endMs == match.endMs) || (startMs < match.endMs && match.startMs < endMs)
    }
}

extension SearchAnswer.Result {
    /// Where the words that were found sit in `snippet`, each with the punctuation after it.
    public var snippetMatches: [Range<String.Index>] {
        let found = Set(matches.map { $0.text.trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters)) })
        return found.filter { !$0.isEmpty }.flatMap { word in
            // Unicode's word boundaries, because not every language puts spaces between words.
            snippet.ranges(of: Regex {
                Anchor.wordBoundary
                word
                Anchor.wordBoundary
                ZeroOrMore(/\p{P}/)
            }.ignoresCase())
        }
    }

    /// How often the one word that was looked for was said in the recording. Nil when the answer doesn't tell: for
    /// several words, for a place found by its meaning, and when there are more than the server lists.
    public func timesSaid(_ query: String) -> Int? {
        let edges = CharacterSet.whitespacesAndNewlines.union(.punctuationCharacters)
        let word = query.trimmingCharacters(in: edges)
        guard !word.isEmpty, !word.contains(where: \.isWhitespace), !matches.isEmpty, matches.count < 100 else { return nil }
        let isTheWord = matches.allSatisfy { $0.text.trimmingCharacters(in: edges).caseInsensitiveCompare(word) == .orderedSame }
        return isTheWord ? matches.count : nil
    }
}
