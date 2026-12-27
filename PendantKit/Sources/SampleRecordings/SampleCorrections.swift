import Foundation

/// What somebody trying the samples corrects in them. Gone with the samples.
///
/// The conversations are written in advance, so nothing in them was misheard and nobody makes their
/// transcripts again: no correction ever loses its place.
struct SampleCorrections {
    /// Another line of the same recording, with the words corrected that were just corrected in one.
    struct Same {
        let line: SampleContent.Line
        let text: String
    }

    private struct Place: Hashable {
        let recording: Int
        let startMs: Int
    }

    private var texts: [Place: String] = [:]
    private var titles: [Int: String] = [:]

    func title(of recording: Int) -> String? { titles[recording] }

    mutating func entitle(_ recording: Int, _ title: String?) { titles[recording] = title }

    /// The line as it is now.
    func line(_ line: SampleContent.Line, in recording: Int) -> SampleContent.Line {
        guard let text = texts[Place(recording: recording, startMs: line.startMs)] else { return line }
        return SampleContent.Line(
            speaker: line.speaker, startMs: line.startMs, endMs: line.endMs, text: text, words: Self.words(text, insteadOf: line)
        )
    }

    mutating func correct(_ line: SampleContent.Line, in recording: Int, to text: String) {
        texts[Place(recording: recording, startMs: line.startMs)] = text == line.text ? nil : text
    }

    /// - Returns: the words that took each other's place between two texts, and the lines that have them too.
    static func same(from was: String, to text: String, in others: [SampleContent.Line]) -> (words: [String: String], lines: [Same]) {
        let (old, new) = (split(was), split(text))
        let (start, end) = ends(old, new)
        guard old.count == new.count else { return ([:], []) }
        let changed = zip(old[start..<old.count - end], new[start..<new.count - end]).map { (bare($0), bare($1)) }.filter { $0 != $1 }
        let words = Dictionary(changed) { first, _ in first }
        return (words, others.compactMap { line in
            let text = split(line.text).map { word in words[bare(word)].map { word.replacing(bare(word), with: $0) } ?? word }
                .joined(separator: " ")
            return text == line.text ? nil : Same(line: line, text: text)
        })
    }

    /// The words that stay at both ends keep their times, and those between share the time that is left there.
    private static func words(_ text: String, insteadOf line: SampleContent.Line) -> [SampleContent.Word] {
        let new = split(text)
        let (start, end) = ends(line.words.map(\.w), new)
        let (before, after) = (line.words[..<start], line.words[(line.words.count - end)...])
        let from = before.last?.e ?? line.startMs, length = (after.first?.s ?? line.endMs) - from
        let between = new[start..<new.count - end]
        return before + between.enumerated().map { place, word in
            SampleContent.Word(
                w: word, s: from + length * place / between.count, e: from + length * (place + 1) / between.count, p: 1
            )
        } + after
    }

    /// How many words are the same at the start, and then at the end.
    private static func ends(_ old: [String], _ new: [String]) -> (Int, Int) {
        let start = zip(old, new).prefix { $0 == $1 }.count
        return (start, zip(old[start...].reversed(), new[start...].reversed()).prefix { $0 == $1 }.count)
    }

    private static func split(_ text: String) -> [String] { text.split(separator: " ").map(String.init) }

    private static func bare(_ word: String) -> String { word.trimmingCharacters(in: .punctuationCharacters) }
}
