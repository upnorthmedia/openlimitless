import Foundation
import Observation

/// Somebody correcting a recording's words, one change at a time.
@MainActor @Observable
public final class Correcting {
    /// What a change is about.
    public enum Place: Hashable, Sendable {
        case title
        case line(Transcript.LineID)
        case sameWords
        case unplaced(Corrections.Unplaced.ID)
    }

    /// Words that are open to be written again.
    public enum Opened: Identifiable, Sendable {
        /// - Parameter was: the same if somebody gave it. Nil for the model's, which can become another at any time.
        case title(String, was: String?)
        /// - Parameter word: the one that was pressed.
        case line(Transcript.Segment, id: Transcript.LineID, word: Int?)

        public var id: Place {
            switch self {
            case .title: .title
            case .line(_, let id, _): .line(id)
            }
        }

        /// The most the server takes, in Unicode code points.
        fileprivate var longest: Int {
            switch self {
            case .title: 200
            case .line: 10_000
            }
        }
    }

    /// Other lines with the same wrong words, before and after they were corrected too.
    public struct Offer: Equatable, Sendable {
        /// The one that was corrected first.
        public let line: Transcript.LineID
        public let same: SameWords
        public fileprivate(set) var isTaken = false
    }

    public var opened: Opened?
    public private(set) var offer: Offer?
    /// What is being changed on the server now.
    public private(set) var changing: Place?
    private var failure: (place: Place, error: ServerError)?
    /// What `opened` says by now, after another device changed it. The next save takes the place of that.
    public private(set) var changedTo: String?

    /// The last page of what the words in `opened` and `offer` were made from. When fewer are left, somebody
    /// deleted the rest, and nothing from here may tell of it any more.
    private var readThrough: Int?
    /// How often `stop()` ended what was open or on its way.
    private var timesStopped = 0

    private let transcript: RecordingTranscript

    public init(_ transcript: RecordingTranscript) { self.transcript = transcript }

    /// What the server's model called the recording. Nil unless somebody gave it another title.
    public var writtenTitle: String? { transcript.corrections?.writtenTitle }

    /// - Parameter word: the one that was pressed. Pressing a word can also count as pressing its line.
    public func open(_ line: Transcript.Segment, id: Transcript.LineID, at word: Int? = nil) {
        if word != nil || opened == nil { open(.line(line, id: id, word: word)) }
    }

    public func openTitle() {
        if let title = transcript.summary?.title { open(.title(title, was: givenTitle)) }
    }

    private func open(_ words: Opened) {
        if offer != nil, !isLeft(readThrough) { stop() }
        opened = words
        readThrough = transcript.saidThrough
    }

    private var givenTitle: String? { writtenTitle == nil ? nil : transcript.summary?.title }

    /// Why the last change was not made, if it was about this.
    public func problem(with place: Place) -> ServerError? { failure?.place == place ? failure?.error : nil }

    public func forgetProblem() {
        failure = nil
        changedTo = nil
    }

    /// Nothing is open or offered any more, also not by what the server still has to answer.
    public func stop() {
        timesStopped += 1
        opened = nil
        offer = nil
        forgetProblem()
    }

    // Each of these returns whether the server did it, and the transcript shows it by then.

    /// Writes this in place of what is open.
    public func save(_ text: String) async -> Bool {
        switch opened {
        case .title: await entitle(text)
        case .line(let line, let id, _): await correct(line, id: id, to: text)
        case nil: true
        }
    }

    /// - Parameter text: what the line should say. The words it has already need no request.
    public func correct(_ line: Transcript.Segment, id: Transcript.LineID, to text: String) async -> Bool {
        let text = Self.tidied(text)
        guard text != line.text else { return true }
        return await change(.line(id)) { [transcript] in
            let asked = CorrectedLine(startMs: line.startMs, number: id.number, count: id.count, was: line.text, text: text)
            let same = try await transcript.correct([asked])
            guard let same, !same.lines.isEmpty, text != line.heard else { return nil }
            return Offer(line: id, same: same)
        }
    }

    /// Gives a line the words again that the server heard.
    @discardableResult
    public func undo(_ line: Transcript.Segment, id: Transcript.LineID) async -> Bool {
        guard let heard = line.heard else { return true }
        return await correct(line, id: id, to: heard)
    }

    /// Corrects the lines that are offered, or gives them back the words they had.
    @discardableResult
    public func takeOffer() async -> Bool {
        guard var offer else { return true }
        let lines = offer.isTaken
            ? offer.same.lines.map {
                CorrectedLine(startMs: $0.startMs, number: $0.number, count: $0.count, was: $0.text, text: $0.was)
            }
            : offer.same.lines
        offer.isTaken.toggle()
        return await change(.sameWords) { [transcript, offer] in
            _ = try await transcript.correct(lines)
            return offer
        }
    }

    /// - Parameter title: nil gives the recording the title again that the server's model wrote.
    @discardableResult
    public func entitle(_ title: String?) async -> Bool {
        let title = title.map(Self.tidied)
        var now = transcript.summary?.title, was = givenTitle
        if case .title(let title, let given) = opened { (now, was) = (title, given) }
        // The model's own title can take the place of what somebody typed again, unless they save it knowing that.
        guard title == nil || title != now || changedTo != nil else { return true }
        return await change(.title) { [transcript, offer, was] in
            try await transcript.entitle(title, was: was)
            return offer
        }
    }

    @discardableResult
    public func remove(_ correction: Corrections.Unplaced) async -> Bool {
        await change(.unplaced(correction.id)) { [transcript, offer] in
            try await transcript.remove(correction)
            return offer
        }
    }

    /// As the server keeps it: on one line, without spaces around it.
    public nonisolated static func tidied(_ text: String) -> String {
        text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    /// What a field holds after something was typed. In one of several lines Return types a line break, also in
    /// place of a word that is selected, and means that the person is done.
    public nonisolated static func typed(_ new: String, after old: String, in opened: Opened) -> (text: String, isDone: Bool) {
        let parts = new.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        if parts.count == 2, parts[0].count + parts[1].count <= old.count, old.hasPrefix(parts[0]), old.hasSuffix(parts[1]) {
            return (old, true)
        }
        let text = parts.count == 1 ? new : parts.joined(separator: " ")
        guard text.unicodeScalars.count > opened.longest else { return (text, false) }
        return (String(String.UnicodeScalarView(text.unicodeScalars.prefix(opened.longest))), false)
    }

    /// - Parameter work: gives what is offered afterwards.
    private func change(_ place: Place, _ work: () async throws -> Offer?) async -> Bool {
        guard changing == nil else { return false }
        let from = opened == nil && offer == nil ? transcript.saidThrough : readThrough
        guard isLeft(from) else {
            stop()
            return false
        }
        changing = place
        forgetProblem()
        defer { changing = nil }
        let stops = timesStopped
        let result: Result<Offer?, any Error>
        do { result = .success(try await work()) } catch { result = .failure(error) }
        let isDone = if case .success = result { true } else { false }
        guard timesStopped == stops else { return isDone }
        guard isLeft(from) else {
            stop()
            return isDone
        }
        switch result {
        case .success(let offer):
            self.offer = offer
            if opened == nil { readThrough = from }
        case .failure(let error as ServerError):
            failure = (place, error)
            if error.saysItChanged, opened?.id == place { openAgain() }
        case .failure: break // Cancelled.
        }
        return isDone
    }

    /// Whether the recording still has all that was read here.
    private func isLeft(_ lastPage: Int?) -> Bool {
        guard let lastPage, let saidThrough = transcript.saidThrough else { return false }
        return saidThrough >= lastPage
    }

    /// The transcript has what is on the server now, and whoever is typing has to see that before they replace it.
    private func openAgain() {
        switch opened {
        case .title(let title, let was):
            openTitle()
            if let now = transcript.summary?.title, now != title || givenTitle != was { changedTo = now }
        case .line(let line, let id, _):
            // Of several lines that start together, nobody can tell which one this is by now.
            guard id.count == 1, case .ready(let words) = transcript.state, let index = words.lineIDs.firstIndex(of: id),
                  words.segments[index].text != line.text else { return }
            open(.line(words.segments[index], id: id, word: nil))
            changedTo = words.segments[index].text
        case nil: break
        }
    }
}
