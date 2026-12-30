import Foundation

/// The API description's own examples, made to fit the simulated pendant's recordings.
enum Examples {
    /// What the server calls the recording in the examples, with words and without.
    static let recordingID = "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4", wordlessID = "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77"

    /// Where every transcript ends. Past the end of every simulated recording, so none of it is missing.
    static let lastPage = 100_000

    /// How often the speech is repeated in the long recording before its pause of 4 minutes, and that
    /// in milliseconds. The pause is not in the audio.
    private static let beforeThePause = 5 * 11740

    /// What the server's model wrote about a recording, if one was chosen.
    enum Summary { case none, ready, failed, withChapters }

    /// Where the invented chapters of the long recording start: at the first line, at the second line of
    /// the speech after the pause, and near the end.
    static let chapters = [("Hello from the pendant", 0), ("Things to remember", beforeThePause + 4680), ("The last reminders", 14 * 11740)]

    /// The words of the speech, once for each time it is repeated in the long recording. Nobody has
    /// chosen a model.
    @Sendable static func transcript(for query: [String: String]) -> Data? { transcript(for: query, summary: .none) }

    /// - Parameters:
    ///   - again: what became of asking for it once more.
    ///   - word: what a new transcript has where the example has `old`.
    static func transcript(
        for query: [String: String], summary: Summary = .none, again: String? = nil, hearing word: String = "", insteadOf old: String = ""
    ) -> Data? {
        var answer = example("transcript")
        switch summary {
        case .ready: break
        case .withChapters:
            answer["summary"] = (answer["summary"] as! [String: Any]).merging([
                "chapters": chapters.map { ["title": $0, "start_ms": $1, "said_at": NSNull()] as [String: Any] },
            ]) { $1 }
        case .none: answer["summary"] = NSNull()
        case .failed:
            answer["summary"] = (answer["summary"] as! [String: Any]).merging([
                "status": "failed", "title": NSNull(), "summary": NSNull(), "action_items": [Any](),
                "error": "The model does not know this name.",
            ]) { $1 }
        }
        var about = recording(answer["recording"], for: query)
        // The title in the example is the model's. Without a summary a title is one the owner wrote.
        if [.none, .failed].contains(summary) { about["title"] = NSNull() }
        answer["recording"] = about
        var transcript = answer["transcript"] as! [String: Any]
        transcript["again"] = again ?? NSNull()
        let segments = (transcript["segments"] as! [[String: Any]]).map { segment in
            var segment = segment
            segment["text"] = (segment["text"] as! String).replacingOccurrences(of: old, with: word)
            segment["words"] = (segment["words"] as! [[String: Any]]).map { heard in
                heard["w"] as? String == old ? heard.merging(["w": word]) { $1 } : heard
            }
            return segment
        }
        transcript["segments"] = (0..<15).flatMap { round in
            segments.map { segment in
                var segment = moved(segment, by: round * 11740, ["start_ms", "end_ms"])
                segment["words"] = (segment["words"] as! [[String: Any]]).map { moved($0, by: round * 11740, ["s", "e"]) }
                return segment
            }
        }
        answer["transcript"] = transcript
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// What a server has written about two recordings, or found in them: the example, and the same again for the
    /// other one, each with its own pages.
    struct AboutTwo: Sendable {
        /// The app's request for a transcript, which names the pendant's storage.
        let request: String
        let first: ClosedRange<Int>, second: ClosedRange<Int>
        static let titles = ["Test recording and three reminders", "The same three reminders"]
        static let claims = ["You wanted to call the dentist.", "You also wanted to buy coffee."]

        func recordings() -> Data? {
            var answer = example("recordings")
            answer["recordings"] = both((answer["recordings"] as! [Any])[0])
            return try? JSONSerialization.data(withJSONObject: answer)
        }

        /// A recap of the first one's day.
        func recaps() -> Data? {
            var answer = example("recaps")
            var recap = (answer["recaps"] as! [[String: Any]])[0]
            recap["recordings"] = [both((recap["recordings"] as! [Any])[0])[0]]
            answer["recaps"] = [recap]
            return try? JSONSerialization.data(withJSONObject: answer)
        }

        func search(_ query: [String: String], for words: String) -> Data? {
            var answer = example("search-by-meaning")
            let result = (answer["results"] as! [[String: Any]])[0]
            answer["results"] = query["q"] == words ? both(result["recording"]).map { result.merging(["recording": $0]) { $1 } } : []
            return try? JSONSerialization.data(withJSONObject: answer)
        }

        func answer() -> Data {
            var answer = example("ask")
            let claim = (answer["claims"] as! [[String: Any]])[0]
            let citation = (claim["citations"] as! [[String: Any]])[0]
            answer["claims"] = zip(Self.claims, both(citation["recording"])).map { text, recording in
                ["text": text, "citations": [citation.merging(["recording": recording]) { $1 }]]
            }
            return try! JSONSerialization.data(withJSONObject: answer)
        }

        private func both(_ example: Any?) -> [[String: Any]] {
            zip([first, second], zip([recordingID, wordlessID], Self.titles)).map { pages, named in
                recording(example, for: query(of: request)).merging([
                    "id": named.0, "first_page": pages.lowerBound, "last_page": pages.upperBound, "title": named.1,
                ]) { $1 }
            }
        }
    }

    /// One the server gave up on, or hasn't made yet.
    /// - Parameter status: `failed` or `queued`.
    static func withoutWords(_ status: String, for query: [String: String]) -> Data? {
        var answer = example("transcript-\(status)")
        answer["recording"] = recording(answer["recording"], for: query)
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// - Parameter request: the app's request for the transcript of the recording to list.
    static func recordings(_ request: String) -> Data? {
        var answer = example("recordings")
        answer["recordings"] = [recording((answer["recordings"] as! [Any])[0], for: query(of: request))]
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// The one to list, and another in which nobody was heard.
    static func recordings(_ request: String, wordless: ClosedRange<Int>) -> Data? {
        var answer = example("recordings")
        let listed = recording((answer["recordings"] as! [Any])[0], for: query(of: request))
        answer["recordings"] = [listed, listed.merging([
            "id": wordlessID, "first_page": wordless.lowerBound, "last_page": wordless.upperBound, "has_words": false, "title": NSNull(),
        ]) { $1 }]
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// How far the server's model is with a recap. One that is out of date comes with its older text.
    enum Recap { case written, outOfDate, failed }

    /// - Parameters:
    ///   - request: the app's request for the transcript of the day's recording.
    ///   - states: of each recap, newest first. The app shows two for one of its days when the server's days end at
    ///     another hour. Here both are about the one recording, because two can lie on both sides of midnight.
    static func recaps(_ request: String, _ states: [Recap] = [.written]) -> Data? {
        var answer = example("recaps")
        var recap = (answer["recaps"] as! [[String: Any]])[0]
        recap["recordings"] = [recording((recap["recordings"] as! [Any])[0], for: query(of: request))]
        // The last of the three is said again after the pause.
        var items = recap["action_items"] as! [[String: Any]]
        items[2] = moved(items[2], by: beforeThePause, ["start_ms", "end_ms"])
        recap["action_items"] = items
        answer["recaps"] = states.enumerated().map { place, state in
            var one = recap.merging(["day": "2026-12-\(24 - place)"]) { $1 }
            switch state {
            case .written: break
            case .outOfDate: one["status"] = "queued"
            case .failed: one.merge(["status": "failed", "text": NSNull(), "error": "The model does not know this name."]) { $1 }
            }
            return one
        }
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// The app shows what a server says about recordings only once it has its recaps too, even if there are none.
    static func noRecaps() -> Data? {
        try? JSONSerialization.data(withJSONObject: example("recaps").merging(["recaps": [Any]()]) { $1 })
    }

    /// The example's answer to its question, and none to any other. Each with the example's notice.
    /// - Parameter transcriptRequest: the app's request for the transcript of the recording to answer from.
    static func answer(to request: Request, from transcriptRequest: String) -> Data {
        var answer = example("ask")
        guard request.json["question"] as? String == answer["question"] as? String else { return data("ask-nothing-found") }
        var claims = answer["claims"] as! [[String: Any]]
        var citations = claims[0]["citations"] as! [[String: Any]]
        citations[0]["recording"] = recording(citations[0]["recording"], for: query(of: transcriptRequest))
        claims[0]["citations"] = citations
        answer["claims"] = claims
        answer["notice"] = example("ask-nothing-found")["notice"]
        return try! JSONSerialization.data(withJSONObject: answer)
    }

    /// - Parameters:
    ///   - request: the app's request for the transcript of the recording to find.
    ///   - words: what finds it, instead of the example's own query. Nothing else does.
    ///   - afterThePause: finds them where they are said again after the pause.
    static func search(
        _ query: [String: String], found request: String, example name: String = "search", for words: String? = nil,
        afterThePause: Bool = false
    ) -> Data? {
        var answer = example(name)
        var results = answer["results"] as! [[String: Any]]
        results[0]["recording"] = recording(results[0]["recording"], for: self.query(of: request))
        if afterThePause {
            results[0]["matches"] = (results[0]["matches"] as! [[String: Any]]).map { moved($0, by: beforeThePause, ["start_ms", "end_ms"]) }
        }
        answer["results"] = query["q"] == words ?? answer["query"] as? String ? results : []
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// Finds words in a recording that this iPhone doesn't have.
    static func search(_ query: [String: String], for words: String, saidAt: Date, inOneFrom start: Date) -> Data? {
        var answer = example("search")
        var result = (answer["results"] as! [[String: Any]])[0]
        result["recording"] = (result["recording"] as! [String: Any]).merging(["started_at": start.formatted(.iso8601)]) { $1 }
        result["matches"] = (result["matches"] as! [[String: Any]]).map { $0.merging(["said_at": saidAt.formatted(.iso8601)]) { $1 } }
        answer["results"] = query["q"] == words ? [result] : []
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// The words of the speech, said by two people. Every sixth line is too short to tell whose it is.
    /// - Parameters:
    ///   - names: of those who have one, by the speaker's number. Nil while nobody knows who speaks.
    ///   - lines: who said single ones instead of their speaker, by the start. Nil for nobody known.
    static func conversation(for query: [String: String], names: [Int: Person]?, lines: [Int: Person?] = [:]) -> Data? {
        var others: [Person] = []
        func number(_ person: Person) -> Int {
            if let known = names?.first(where: { $0.value.id == person.id })?.key { return known }
            if !others.contains(where: { $0.id == person.id }) { others.append(person) }
            return 3 + others.firstIndex { $0.id == person.id }!
        }
        var answer = try! JSONSerialization.jsonObject(with: transcript(for: query)!) as! [String: Any]
        var transcript = answer["transcript"] as! [String: Any]
        let turns: [Int?] = [1, 1, 2, 1, nil, 2]
        transcript["segments"] = (transcript["segments"] as! [[String: Any]]).enumerated().map { index, segment in
            let speaker = lines[segment["start_ms"] as! Int].map { $0.map(number) } ?? turns[index % turns.count]
            return segment.merging(["speaker": names == nil ? NSNull() : speaker as Any? ?? NSNull()]) { $1 }
        }
        transcript["speakers_status"] = names == nil ? "queued" : "ready"
        transcript["speakers"] = names.map { names in
            let speakers = [(1, names[1]), (2, names[2])] + others.enumerated().map { ($0 + 3, Optional($1)) }
            return speakers.map { ["number": $0, "person": $1.map { ["id": $0.id, "name": $0.name] } ?? NSNull()] as [String: Any] }
        } ?? []
        transcript["lines_named"] = !lines.isEmpty
        answer["transcript"] = transcript
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    struct Person: Sendable {
        let id: String
        var name: String
    }

    static func query(of request: String) -> [String: String] {
        let items = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
        return Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value ?? "") })
    }

    private static func recording(_ example: Any?, for query: [String: String]) -> [String: Any] {
        var recording = example as! [String: Any]
        recording["pendant_id"] = query["pendant_id"]
        recording["storage_instance"] = query["storage_instance"]
        recording["first_page"] = Int(query["first_page"] ?? "")
        recording["last_page"] = lastPage
        recording["duration_ms"] = 15 * 11740
        return recording
    }

    private static func moved(_ times: [String: Any], by offset: Int, _ names: [String]) -> [String: Any] {
        names.reduce(into: times) { $0[$1] = ($0[$1] as! Int) + offset }
    }

    static func data(_ name: String) -> Data {
        try! Data(contentsOf: Bundle(for: StandInServer.self).url(forResource: name, withExtension: "json")!)
    }

    private static func example(_ name: String) -> [String: Any] {
        try! JSONSerialization.jsonObject(with: data(name)) as! [String: Any]
    }
}
