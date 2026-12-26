import Foundation

/// The API description's own examples, made to fit the simulated pendant's recordings.
enum Examples {
    /// What the server's model wrote about a recording, if one was chosen.
    enum Summary { case none, ready, failed }

    /// The words of the speech, once for each time it is repeated in the long recording. Nobody has
    /// chosen a model.
    @Sendable static func transcript(for query: [String: String]) -> Data? { transcript(for: query, summary: .none) }

    static func transcript(for query: [String: String], summary: Summary) -> Data? {
        var answer = example("transcript")
        switch summary {
        case .ready: break
        case .none: answer["summary"] = NSNull()
        case .failed:
            answer["summary"] = (answer["summary"] as! [String: Any]).merging([
                "status": "failed", "title": NSNull(), "summary": NSNull(), "action_items": [Any](),
                "error": "The model does not know this name.",
            ]) { $1 }
        }
        answer["recording"] = recording(answer["recording"], for: query)
        var transcript = answer["transcript"] as! [String: Any]
        let segments = transcript["segments"] as! [[String: Any]]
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

    /// - Parameter request: the app's request for the transcript of the recording to list.
    static func recordings(_ request: String) -> Data? {
        var answer = example("recordings")
        answer["recordings"] = [recording((answer["recordings"] as! [Any])[0], for: query(of: request))]
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// - Parameters:
    ///   - request: the app's request for the transcript of the day's recording.
    ///   - isWritten: false when the model gave up on the day.
    static func recaps(_ request: String, isWritten: Bool = true) -> Data? {
        var answer = example("recaps")
        var recap = (answer["recaps"] as! [[String: Any]])[0]
        recap["recordings"] = [recording((recap["recordings"] as! [Any])[0], for: query(of: request))]
        if !isWritten { recap.merge(["status": "failed", "text": NSNull(), "error": "The model does not know this name."]) { $1 } }
        answer["recaps"] = [recap]
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    /// - Parameter request: the app's request for the transcript of the recording to find.
    static func search(_ query: [String: String], found request: String) -> Data? {
        var answer = example("search")
        var results = answer["results"] as! [[String: Any]]
        results[0]["recording"] = recording(results[0]["recording"], for: self.query(of: request))
        answer["results"] = query["q"] == answer["query"] as? String ? results : []
        return try? JSONSerialization.data(withJSONObject: answer)
    }

    private static func query(of request: String) -> [String: String] {
        let items = URLComponents(string: String(request.split(separator: " ")[1]))?.queryItems ?? []
        return Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value ?? "") })
    }

    private static func recording(_ example: Any?, for query: [String: String]) -> [String: Any] {
        var recording = example as! [String: Any]
        recording["pendant_id"] = query["pendant_id"]
        recording["storage_instance"] = query["storage_instance"]
        recording["first_page"] = Int(query["first_page"] ?? "")
        // Past the end of every simulated recording, so none of it is missing.
        recording["last_page"] = 100_000
        recording["duration_ms"] = 15 * 11740
        return recording
    }

    private static func moved(_ times: [String: Any], by offset: Int, _ names: [String]) -> [String: Any] {
        names.reduce(into: times) { $0[$1] = ($0[$1] as! Int) + offset }
    }

    private static func example(_ name: String) -> [String: Any] {
        let url = Bundle(for: StandInServer.self).url(forResource: name, withExtension: "json")!
        return try! JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [String: Any]
    }
}
