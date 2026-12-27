import Foundation

/// Who speaks in the samples, as somebody trying them says. Gone with the samples.
///
/// A name stays in the recording it was given in. A real server would look for the voice in the others too.
struct SamplePeople {
    struct Speaker: Hashable {
        let recording: Int
        let number: Int
    }

    enum Refusal: Error { case unknown, nameTaken }

    private var names: [String: String] = [:]
    private var speakers: [Speaker: String] = [:]
    private var added = 0
    private(set) var selfID: String?

    var byName: [(id: String, name: String)] {
        names.map { ($0.key, $0.value) }.sorted { $0.name.lowercased() < $1.name.lowercased() }
    }

    func person(_ speaker: Speaker) -> (id: String, name: String)? {
        speakers[speaker].flatMap { id in names[id].map { (id, $0) } }
    }

    /// The name of somebody known means that person, and any other adds one.
    mutating func name(_ speaker: Speaker, _ name: String) {
        if let known = id(of: name) {
            speakers[speaker] = known
        } else {
            added += 1
            let id = String(format: "00000000-0000-7000-8000-1%011d", added)
            names[id] = name
            speakers[speaker] = id
        }
    }

    mutating func rename(_ id: String, _ name: String) throws(Refusal) {
        guard names[id] != nil else { throw .unknown }
        guard [nil, id].contains(self.id(of: name)) else { throw .nameTaken }
        names[id] = name
    }

    mutating func remove(_ id: String) throws(Refusal) {
        guard names.removeValue(forKey: id) != nil else { throw .unknown }
        speakers = speakers.filter { $0.value != id }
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
