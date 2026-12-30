import Foundation

/// Who speaks in the samples, as somebody trying them says. Gone with the samples.
///
/// A name stays in the recording it was given in. A real server would look for the voice in the others too.
struct SamplePeople {
    struct Speaker: Hashable {
        let recording: Int
        let number: Int
    }

    struct Line: Hashable {
        let recording: Int
        let startMs: Int
    }

    enum Refusal: Error { case unknown, nameTaken }

    private var names: [String: String] = [:]
    private var speakers: [Speaker: String] = [:]
    /// Lines that somebody else said than their speaker. Nil for nobody known.
    private var lines: [Line: String?] = [:]
    private var added = 0
    private(set) var selfID: String?

    var byName: [(id: String, name: String)] {
        names.map { ($0.key, $0.value) }.sorted { $0.name.lowercased() < $1.name.lowercased() }
    }

    func person(_ speaker: Speaker) -> (id: String, name: String)? {
        speakers[speaker].flatMap { id in names[id].map { (id, $0) } }
    }

    mutating func name(_ speaker: Speaker, _ name: String) { speakers[speaker] = person(called: name) }

    /// - Parameter name: nil for a line that nobody known said.
    mutating func name(_ said: [Line], _ name: String?) {
        let id = name.map { person(called: $0) }
        for line in said { lines[line] = .some(id) }
    }

    func hasLines(in recording: Int) -> Bool { lines.keys.contains { $0.recording == recording } }

    /// Who speaks in a recording, and in which of its lines. Somebody who only has single lines comes after the others.
    func said(in recording: Int, _ written: [SampleContent.Line]) -> (speakers: [(number: Int, person: (id: String, name: String)?)], lines: [Int?]) {
        var known = Set(written.map(\.speaker)).sorted().map { (number: $0, person: person(.init(recording: recording, number: $0))) }
        let numbers = written.map { line -> Int? in
            guard let other = lines[Line(recording: recording, startMs: line.startMs)] else { return line.speaker }
            guard let id = other, let name = names[id] else { return nil }
            if let speaker = known.first(where: { $0.person?.id == id }) { return speaker.number }
            known.append((known.count + 1, (id, name)))
            return known.count
        }
        return (known.filter { numbers.contains($0.number) }, numbers)
    }

    /// The name of somebody known means that person, and any other adds one.
    private mutating func person(called name: String) -> String {
        if let known = id(of: name) { return known }
        added += 1
        let id = String(format: "00000000-0000-7000-8000-1%011d", added)
        names[id] = name
        return id
    }

    mutating func rename(_ id: String, _ name: String) throws(Refusal) {
        guard names[id] != nil else { throw .unknown }
        guard [nil, id].contains(self.id(of: name)) else { throw .nameTaken }
        names[id] = name
    }

    mutating func remove(_ id: String) throws(Refusal) {
        guard names.removeValue(forKey: id) != nil else { throw .unknown }
        speakers = speakers.filter { $0.value != id }
        lines = lines.mapValues { $0 == id ? nil : $0 }
        if selfID == id { selfID = nil }
    }

    mutating func markSelf(_ id: String?) throws(Refusal) {
        guard id.map({ names[$0] != nil }) ?? true else { throw .unknown }
        selfID = id
    }

    private func id(of name: String) -> String? {
        names.first { $0.value.lowercased() == name.lowercased() }?.key
    }
}
