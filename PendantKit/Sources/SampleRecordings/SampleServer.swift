import Foundation
import PendantSimulator
import ServerKit
import Synchronization

/// Answers the app from the bundled content, inside the app, in the shapes `docs/api` describes.
///
/// Nothing it is asked leaves the iPhone: its session hands every request to `SampleProtocol`, which
/// has no way to the network, and an address under `.invalid` can never be anybody's.
final class SampleServer: Sendable {
    struct Request: Sendable {
        let method: String
        let path: String
        let query: [String: String]
        let body: Data
    }

    static let code = "samples"

    let host = "\(UUID().uuidString.lowercased()).invalid"
    let session: URLSession
    private let content: SampleContent
    private let entries: [SampleTimeline.Entry]
    private let calendar: Calendar
    private let people = Mutex(SamplePeople())
    private let corrections = Mutex(SampleCorrections())

    init(_ content: SampleContent, _ timeline: SampleTimeline, calendar: Calendar) {
        self.content = content
        entries = timeline.entries
        self.calendar = calendar
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [SampleProtocol.self]
        session = URLSession(configuration: configuration)
        SampleProtocol.servers.withLock { $0[host] = self }
    }

    /// From here on every request fails as if there were no such server.
    func close() {
        SampleProtocol.servers.withLock { _ = $0.removeValue(forKey: host) }
    }

    /// The status and the JSON. A page sent here is refused like anything else that isn't answered.
    func answer(_ request: Request) -> (Int, Data) {
        var answer: [String: Any]?
        switch (request.method, request.path) {
        case ("POST", "/v1/pair"):
            answer = identity
            answer?["token"] = Self.code
        case ("GET", "/v1/me"):
            answer = identity
        case ("GET", "/v1/recordings"):
            answer = ["recordings": entries.indices.reversed().map(listed), "next_before": NSNull()]
        case ("GET", "/v1/transcript"):
            answer = entries.indices.first {
                request.query["pendant_id"] == String(SimulatedPendant.deviceID)
                    && request.query["storage_instance"] == String(SampleTimeline.storageInstance)
                    && request.query["first_page"] == String(entries[$0].pages.lowerBound)
            }.map(transcript)
        case ("GET", let path) where path.hasPrefix("/v1/recordings/") && path.hasSuffix("/transcript"):
            answer = entries.indices.first { path == "/v1/recordings/\(Self.id($0))/transcript" }.map(transcript)
        case ("GET", "/v1/search"):
            answer = search(request.query["q"] ?? "")
        case ("POST", "/v1/ask"):
            answer = ask((try? JSONDecoder().decode([String: String].self, from: request.body))?["question"] ?? "")
        case ("GET", "/v1/recaps"):
            answer = recaps(before: request.query["before"])
        case ("PUT", let path) where path.hasPrefix("/v1/recordings/") && path.hasSuffix("/lines"):
            answer = correct(path, request.body)
        case ("PUT", let path) where path.hasPrefix("/v1/recordings/") && path.hasSuffix("/title"):
            answer = entitle(path, request.body)
        case ("PUT", let path) where path.hasPrefix("/v1/recordings/") && path.hasSuffix("/lines/speaker"):
            answer = nameLines(path, request.body)
        case ("PUT", let path) where path.hasPrefix("/v1/recordings/"):
            answer = nameSpeaker(path, request.body)
        case (_, let path) where path.hasPrefix("/v1/people"):
            do throws(SamplePeople.Refusal) {
                answer = try people(request)
            } catch {
                guard error == .nameTaken else { break }
                return (409, Self.error("name_taken", "Someone else already has that name."))
            }
            if answer?.isEmpty == true { return (204, Data()) }
        default: break
        }
        guard var answer else { return (404, Self.error("not_found", "The samples don't have that.")) }
        // Every answer but the server's description of itself says which copy of the server it is from.
        if answer["server"] == nil { answer["restore_id"] = Self.id(0) }
        return (request.path == "/v1/pair" ? 201 : 200, Self.json(answer))
    }

    // MARK: - Answers

    private var identity: [String: Any] {
        [
            "server": ["id": host, "name": "Samples", "restore_id": Self.id(0), "version": "1"],
            "device": ["id": Self.id(0), "name": "iPhone"], "owner": ["id": Self.id(0), "name": "Samples"],
            "language_model": ["provider": "local"], "tools": [String](),
        ]
    }

    private static func id(_ index: Int) -> String { "00000000-0000-7000-8000-00000000000\(index)" }

    private func recording(_ index: Int) -> [String: Any] {
        let entry = entries[index]
        return [
            "id": Self.id(index), "pendant_id": String(SimulatedPendant.deviceID),
            "storage_instance": String(SampleTimeline.storageInstance),
            "first_page": entry.pages.lowerBound, "last_page": entry.pages.upperBound,
            "started_at": entry.startedAt.ISO8601Format(), "duration_ms": entry.durationMs,
            "has_encrypted_audio": false, "transcript_status": "ready", "has_words": !entry.recording.lines.isEmpty,
            "title": title(index) ?? NSNull(),
        ]
    }

    /// As the list has it: also with the names of who else speaks in it, whoever says most first.
    private func listed(_ index: Int) -> [String: Any] {
        let people = people.withLock { $0 }
        let written = entries[index].recording.lines, said = people.said(in: index, written)
        let words = zip(written, said.lines).reduce(into: [String: Int]()) { words, line in
            guard let person = said.speakers.first(where: { $0.number == line.1 })?.person, person.id != people.selfID else { return }
            words[person.name, default: 0] += line.0.words.count
        }
        return recording(index).merging(["people": words.sorted { ($1.value, $0.key) < ($0.value, $1.key) }.map(\.key)]) { $1 }
    }

    private func title(_ index: Int) -> String? {
        corrections.withLock { $0.title(of: index) } ?? entries[index].recording.title
    }

    /// With what somebody corrected in them.
    private func lines(_ index: Int) -> [SampleContent.Line] {
        corrections.withLock { corrections in entries[index].recording.lines.map { corrections.line($0, in: index) } }
    }

    /// When something was said, in the recording and by the clock.
    private func times(_ startMs: Int, _ endMs: Int, in index: Int) -> [String: Any] {
        func clock(_ milliseconds: Int) -> String {
            entries[index].startedAt.addingTimeInterval(Double(milliseconds) / 1000).ISO8601Format()
        }
        return ["start_ms": startMs, "end_ms": endMs, "said_at": clock(startMs), "said_until": clock(endMs)]
    }

    private func transcript(_ index: Int) -> [String: Any] {
        let sample = entries[index].recording, lines = lines(index)
        let said = people.withLock { $0.said(in: index, sample.lines) }
        return [
            "recording": recording(index),
            "transcript": [
                "status": "ready", "language": "en", "engine": "samples", "model": "samples",
                "text": lines.map(\.text).joined(separator: " "), "error": NSNull(), "again": NSNull(),
                "segments": lines.indices.map { place in
                    let line = lines[place], heard = sample.lines[place].text
                    return [
                        "speaker": said.lines[place] ?? NSNull(), "text": line.text, "heard": line.text == heard ? NSNull() : heard,
                        "words": line.words.map { ["w": $0.w, "s": $0.s, "e": $0.e, "p": $0.p] as [String: Any] },
                    ].merging(times(line.startMs, line.endMs, in: index)) { $1 }
                },
                "speakers_status": "ready",
                "speakers": said.speakers.map { ["number": $0.number, "person": $0.person.map(Self.person) ?? NSNull()] as [String: Any] },
                "lines_named": people.withLock { $0.hasLines(in: index) },
            ] as [String: Any],
            "summary": [
                "status": "ready", "title": title(index) ?? NSNull(), "summary": sample.summary ?? NSNull(),
                "action_items": sample.actionItems.map { actionItem($0, in: index) },
                // A server writes them only for recordings of 15 minutes and longer.
                "chapters": [Any](), "provider": "local", "model": "samples", "error": NSNull(),
            ] as [String: Any],
            "corrections": [
                "written_title": (title(index) == sample.title ? nil : sample.title) ?? NSNull(), "unplaced": [Any](),
            ] as [String: Any],
        ]
    }

    /// - Parameter path: `/v1/recordings/{id}/lines`.
    private func correct(_ path: String, _ body: Data) -> [String: Any]? {
        struct Asked: Decodable {
            struct Line: Decodable { let start_ms: Int, was: String, text: String }
            let lines: [Line]
        }
        guard let index = entries.indices.first(where: { path == "/v1/recordings/\(Self.id($0))/lines" }),
              let asked = try? JSONDecoder().decode(Asked.self, from: body).lines, let first = asked.first else { return nil }
        // No two lines of a sample start together.
        let now = Dictionary(uniqueKeysWithValues: lines(index).map { ($0.startMs, $0.text) })
        guard asked.allSatisfy({ now[$0.start_ms] == $0.was }) else { return nil }
        corrections.withLock { corrections in
            for line in entries[index].recording.lines {
                if let text = asked.first(where: { $0.start_ms == line.startMs })?.text { corrections.correct(line, in: index, to: text) }
            }
        }
        let same = asked.count == 1 ? SampleCorrections.same(from: first.was, to: first.text, in: lines(index)) : (words: [:], lines: [])
        return transcript(index).merging(["same_words": [
            "words": same.words.map { ["heard": $0, "corrected": $1] },
            "lines": same.lines.map {
                ["start_ms": $0.line.startMs, "number": 1, "count": 1, "was": $0.line.text, "text": $0.text] as [String: Any]
            },
        ] as [String: Any]]) { $1 }
    }

    /// - Parameter path: `/v1/recordings/{id}/title`.
    private func entitle(_ path: String, _ body: Data) -> [String: Any]? {
        guard let index = entries.indices.first(where: { path == "/v1/recordings/\(Self.id($0))/title" }),
              let asked = try? JSONDecoder().decode([String: String?].self, from: body), let title = asked["title"] else { return nil }
        corrections.withLock { $0.entitle(index, title) }
        return transcript(index)
    }

    private func actionItem(_ item: SampleContent.ActionItem, in index: Int) -> [String: Any] {
        ["text": item.text].merging(times(item.startMs, item.endMs, in: index)) { $1 }
    }

    private static func person(_ id: String, _ name: String) -> Any { ["id": id, "name": name] }

    /// - Parameter path: `/v1/recordings/{id}/speakers/{number}`.
    private func nameSpeaker(_ path: String, _ body: Data) -> [String: Any]? {
        guard let name = Self.name(in: body), let index = entries.indices.first(where: { path.contains("/\(Self.id($0))/") }),
              let speaker = people.withLock({ $0.said(in: index, entries[index].recording.lines) }).speakers
              .first(where: { path.hasSuffix("/speakers/\($0.number)") }) else { return nil }
        people.withLock { people in
            let written = entries[index].recording.lines
            if written.contains(where: { $0.speaker == speaker.number }) {
                people.name(.init(recording: index, number: speaker.number), name)
            } else {
                // Somebody who only has the lines that were given to them.
                let theirs = zip(written, people.said(in: index, written).lines).filter { $0.1 == speaker.number }.map(\.0)
                people.name(theirs.map { .init(recording: index, startMs: $0.startMs) }, name)
            }
        }
        return transcript(index)
    }

    /// - Parameter path: `/v1/recordings/{id}/lines/speaker`.
    private func nameLines(_ path: String, _ body: Data) -> [String: Any]? {
        struct Asked: Decodable {
            struct Line: Decodable { let start_ms: Int, text: String }
            let lines: [Line], name: String?
        }
        guard let index = entries.indices.first(where: { path == "/v1/recordings/\(Self.id($0))/lines/speaker" }),
              let asked = try? JSONDecoder().decode(Asked.self, from: body), !asked.lines.isEmpty else { return nil }
        // No two lines of a sample start together.
        let now = Dictionary(uniqueKeysWithValues: lines(index).map { ($0.startMs, $0.text) })
        guard asked.lines.allSatisfy({ now[$0.start_ms] == $0.text }) else { return nil }
        people.withLock { $0.name(asked.lines.map { .init(recording: index, startMs: $0.start_ms) }, asked.name) }
        return transcript(index)
    }

    /// - Returns: nothing in it where a server answers without a body, and nil for what it doesn't know.
    private func people(_ request: Request) throws(SamplePeople.Refusal) -> [String: Any]? {
        let id = String(request.path.dropFirst("/v1/people/".count))
        switch request.method {
        case "GET":
            let (all, selfID) = people.withLock { ($0.byName, $0.selfID) }
            return ["people": all.map(Self.person), "self_id": selfID ?? NSNull()]
        case "PUT":
            guard let body = try? JSONDecoder().decode([String: String?].self, from: request.body), let marked = body["person_id"] else { return nil }
            try people.withLock { people throws(SamplePeople.Refusal) in try people.markSelf(marked) }
            return [:]
        case "PATCH":
            guard let name = Self.name(in: request.body) else { return nil }
            try people.withLock { people throws(SamplePeople.Refusal) in try people.rename(id, name) }
            return ["person": Self.person(id, name)]
        case "DELETE":
            try people.withLock { people throws(SamplePeople.Refusal) in try people.remove(id) }
            return [:]
        default: return nil
        }
    }

    private static func name(in body: Data) -> String? {
        (try? JSONDecoder().decode([String: String].self, from: body))?["name"]
    }

    /// The conversations that have every word, or the start of one: people read results while they type.
    /// Without any, those that answer the words as a question, as a server that searches by meaning does.
    private func search(_ query: String) -> [String: Any] {
        let typed = query.split { !$0.isLetter && !$0.isNumber }.map(String.init)
        let wanted = typed.map { $0.lowercased() }
        func isWanted(_ word: SampleContent.Word) -> Bool {
            Self.words(word.w).contains { spoken in wanted.contains { spoken.hasPrefix($0) } }
        }
        let found = entries.indices.reversed().compactMap { index -> (result: [String: Any], missing: [String])? in
            let lines = lines(index)
            let spoken = lines.flatMap { Self.words($0.text) }
            let missing = typed.filter { word in !spoken.contains { $0.hasPrefix(word.lowercased()) } }
            let matches = lines.map { line in (line, line.words.filter(isWanted)) }
            guard missing.count < wanted.count, let best = matches.max(by: { $0.1.count < $1.1.count }) else { return nil }
            let result: [String: Any] = [
                "recording": recording(index), "snippet": best.0.text,
                "matches": best.1.map { match($0.w, $0.s, $0.e, in: index) },
            ]
            return (result, missing)
        }
        var results = found.filter(\.missing.isEmpty).map(\.result)
        if results.isEmpty { results = searchByMeaning(query) }
        let partial = found.filter { results.isEmpty && $0.missing.count == 1 }
            .map { $0.result.merging(["missing_word": $0.missing[0]]) { $1 } }
        return ["query": query, "can_ask": true, "untranscribed": 0, "results": results, "partial_results": partial]
    }

    private func searchByMeaning(_ query: String) -> [[String: Any]] {
        let found = Dictionary(grouping: topics(sharingWordsWith: query), by: \.recording)
        return found.sorted { $0.key > $1.key }.map { index, topics in
            let spoken = self.lines(index), lines = topics.map { spoken[$0.line] }
            return ["recording": recording(index), "snippet": lines[0].text, "matches": lines.map { match($0.text, $0.startMs, $0.endMs, in: index) }]
        }
    }

    /// Those with the most words of the question. None is an answer too.
    private func topics(sharingWordsWith question: String) -> [SampleContent.Topic] {
        let asked = Set(Self.words(question))
        let scores = content.topics.map { $0.words.intersection(asked).count }
        let best = scores.max() ?? 0
        return zip(content.topics, scores).filter { best > 0 && $0.1 == best }.map(\.0)
    }

    private func match(_ text: String, _ startMs: Int, _ endMs: Int, in index: Int) -> [String: Any] {
        ["text": text].merging(times(startMs, endMs, in: index)) { $1 }
    }

    private func ask(_ question: String) -> [String: Any] {
        let claims = topics(sharingWordsWith: question).map { topic -> [String: Any] in
            let line = lines(topic.recording)[topic.line]
            return [
                "text": topic.answer,
                "citations": [[
                    "recording": recording(topic.recording),
                    "match": match(line.text, line.startMs, line.endMs, in: topic.recording),
                ] as [String: Any]],
            ]
        }
        return ["question": question, "notice": NSNull(), "claims": claims, "provider": "local", "model": "samples"]
    }

    /// One day, the one the first conversation was had on.
    private func recaps(before: String?) -> [String: Any] {
        let first = entries[0].startedAt
        let date = calendar.dateComponents([.year, .month, .day], from: first)
        let day = String(format: "%04d-%02d-%02d", date.year ?? 0, date.month ?? 0, date.day ?? 0)
        // Its text is about the first two conversations. Just after midnight the third, from 20 minutes ago, is on that
        // day too.
        let ofTheDay = [1, 2]
        let recap: [String: Any] = [
            "day": day, "status": "ready", "text": content.recap, "error": NSNull(),
            "recordings": ofTheDay.map(recording),
            "action_items": ofTheDay.flatMap { index in
                entries[index].recording.actionItems.map { actionItem($0, in: index).merging(["recording_id": Self.id(index)]) { $1 } }
            },
        ]
        return [
            "time_zone": calendar.timeZone.identifier, "recaps": before.map { day < $0 } ?? true ? [recap] : [],
            "next_before": NSNull(),
        ]
    }

    private static func words(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    private static func error(_ code: String, _ message: String) -> Data {
        json(["error": ["code": code, "message": message]])
    }

    private static func json(_ object: [String: Any]) -> Data {
        (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
    }
}

/// Takes every request of a sample server's session, so none can reach the network.
private final class SampleProtocol: URLProtocol {
    static let servers = Mutex<[String: SampleServer]>([:])

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url, let server = Self.servers.withLock({ $0[url.host() ?? ""] }) else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotFindHost))
            return
        }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let (status, data) = server.answer(SampleServer.Request(
            method: request.httpMethod ?? "GET", path: url.path,
            query: Dictionary(query.map { ($0.name, $0.value ?? "") }) { first, _ in first }, body: Self.body(of: request)
        ))
        if let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil) {
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        }
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }

    /// URLSession hands a protocol the body as a stream.
    private static func body(of request: URLRequest) -> Data {
        guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
        stream.open()
        defer { stream.close() }
        var body = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while case let count = stream.read(&buffer, maxLength: buffer.count), count > 0 { body.append(contentsOf: buffer[..<count]) }
        return body
    }
}
