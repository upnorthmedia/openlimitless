import Foundation
import os

/// The long recording on a server that heard "stimulated" each time the speech says "simulated", and that
/// keeps what somebody corrects there as the API describes it.
final class StandInCorrections: Sendable {
    private struct State {
        /// The request that opened the recording.
        var opened: [String: String] = [:]
        /// The words that lines were given, by when they start.
        var lines: [Int: String] = [:]
        var title: String?
        /// What has no place in this transcript.
        var lost: (heard: String, corrected: String)?
    }

    private static let said = "simulated", heard = "stimulated"
    private static let recording = "/v1/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4"

    private let state = OSAllocatedUnfairLock(initialState: State())

    /// - Parameter lost: what was corrected at 9.94 seconds before the server made this transcript, and to what.
    init(on server: StandInServer, lost: (heard: String, corrected: String)? = nil) {
        state.withLock { $0.lost = lost }
        server.answer("GET /v1/transcript") { [self] request in
            state.withLock { $0.opened = request.query }
            return answer()
        }
        server.answer("PUT \(Self.recording)/lines") { [self] in correct($0.json["lines"] as! [[String: Any]]) }
        server.answer("PUT \(Self.recording)/title") { [self] request in
            guard state.withLock({ $0.title }) == request.json["was"] as? String else {
                return .json("409 Conflict", Examples.data("error-title-changed"))
            }
            state.withLock { $0.title = request.json["title"] as? String }
            return answer()
        }
        server.answer("DELETE \(Self.recording)/corrections/c1") { [self] _ in
            state.withLock { $0.lost = nil }
            return answer()
        }
    }

    var isUnchanged: Bool { state.withLock { $0.lines.isEmpty } }

    /// Corrects the line that starts then on another device.
    func correctElsewhere(at startMs: Int, to text: String) { state.withLock { $0.lines[startMs] = text } }

    private func correct(_ lines: [[String: Any]]) -> StandInServer.Answer {
        let before = texts
        // No two lines of the recording start together.
        guard lines.allSatisfy({
            $0["number"] as? Int == 1 && $0["count"] as? Int == 1 && before[$0["start_ms"] as! Int] == $0["was"] as? String
        }) else {
            return .json("409 Conflict", Examples.data("error-transcript-changed"))
        }
        let changed = Dictionary(uniqueKeysWithValues: lines.map { ($0["start_ms"] as! Int, $0["text"] as! String) })
        state.withLock { $0.lines.merge(changed) { $1 } }
        let isCorrected = (lines[0]["text"] as! String).contains(Self.said)
        let others = texts.filter { isCorrected && $1.contains(Self.heard) }.sorted { $0.key < $1.key }
        return answer(sameWords: [
            "words": others.isEmpty ? [] : [["heard": Self.heard, "corrected": Self.said]],
            "lines": others.map {
                ["start_ms": $0, "number": 1, "count": 1, "was": $1, "text": $1.replacing(Self.heard, with: Self.said)]
            },
        ])
    }

    private var texts: [Int: String] {
        let segments = (example["transcript"] as! [String: Any])["segments"] as! [[String: Any]]
        let lines = state.withLock { $0.lines }
        return Dictionary(uniqueKeysWithValues: segments.map {
            let start = $0["start_ms"] as! Int
            return (start, lines[start] ?? heard($0))
        })
    }

    private func heard(_ segment: [String: Any]) -> String {
        (segment["text"] as! String).replacing(Self.said, with: Self.heard)
    }

    private var example: [String: Any] {
        let data = Examples.transcript(for: state.withLock { $0.opened }, summary: .ready)!
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    private func answer(sameWords: [String: Any]? = nil) -> StandInServer.Answer {
        let state = state.withLock { $0 }, texts = texts
        var answer = example
        var transcript = answer["transcript"] as! [String: Any]
        transcript["segments"] = (transcript["segments"] as! [[String: Any]]).map { segment in
            let text = texts[segment["start_ms"] as! Int]!, heard = heard(segment)
            let words = zip(segment["words"] as! [[String: Any]], text.split(separator: " "))
            return segment.merging([
                "text": text, "heard": text == heard ? NSNull() : heard, "words": words.map { $0.merging(["w": $1]) { $1 } },
            ]) { $1 }
        }
        answer["transcript"] = transcript
        var summary = answer["summary"] as! [String: Any]
        let written = summary["title"]!
        summary["title"] = state.title ?? written
        answer["summary"] = summary
        answer["corrections"] = [
            "written_title": state.title == nil ? NSNull() : written,
            "unplaced": state.lost.map {
                [["id": "c1", "kind": "words", "start_ms": 9940, "end_ms": 10360, "heard": $0.heard, "corrected": $0.corrected]]
            } ?? [],
        ]
        answer["same_words"] = sameWords
        return .json("200 OK", try! JSONSerialization.data(withJSONObject: answer))
    }
}
