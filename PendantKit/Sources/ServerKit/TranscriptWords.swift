import Foundation

extension Transcript {
    /// The line that has started most recently at a time, which stays the same through a pause.
    public func line(at milliseconds: Int) -> Int? {
        segments.lastIndex { $0.startMs <= milliseconds }
    }
}

extension Transcript.Segment {
    /// The word being said at a time, or nil in a pause.
    public func word(at milliseconds: Int) -> Int? {
        guard let index = words.lastIndex(where: { $0.startMs <= milliseconds }) else { return nil }
        return words[index].covers(milliseconds..<milliseconds + 1) ? index : nil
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
}

extension Transcript.Word {
    public func isPart(of match: SearchAnswer.Match) -> Bool {
        covers(match.startMs..<max(match.endMs, match.startMs + 1))
    }

    fileprivate func covers(_ times: Range<Int>) -> Bool {
        // Engines sometimes give a short word no length. It still has to be markable.
        times.overlaps(startMs..<max(endMs, startMs + 1))
    }
}
