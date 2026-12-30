import Foundation
import os

/// The two people who speak in the simulated pendant's recordings, as the server knows them: what it answers
/// about them changes with what the app says.
final class StandInPeople: Sendable {
    private struct State {
        /// Who has a name, by the speaker's number.
        var names: [Int: Examples.Person] = [:]
        /// Who said single lines instead, by their start. Nil for nobody known.
        var lines: [Int: Examples.Person?] = [:]
        var people: [Examples.Person] = []
        var selfID: String?
    }

    /// The recording in the transcript example.
    private static let recordingID = "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4"

    private let state = OSAllocatedUnfairLock(initialState: State())
    private let server: StandInServer

    init(on server: StandInServer) {
        self.server = server
        server.answer("GET /v1/transcript") { [state] query in
            let (names, lines) = state.withLock { ($0.names, $0.lines) }
            return Examples.conversation(for: query, names: names, lines: lines)
        }
        server.answer("GET /v1/people") { [state] (_: Request) in Self.list(state.withLock { $0 }) }
        for number in [1, 2] {
            server.answer("PUT /v1/recordings/\(Self.recordingID)/speakers/\(number)") { [weak self] in
                self?.name($0) { $0.names[number] = $1 }
            }
        }
        server.answer("PUT /v1/recordings/\(Self.recordingID)/lines/speaker") { [weak self] request in
            let lines = (request.json["lines"] as? [[String: Any]])?.compactMap { $0["start_ms"] as? Int } ?? []
            return self?.name(request) { state, person in for line in lines { state.lines[line] = .some(person) } }
        }
        server.answer("PUT /v1/people/self") { [state] request in
            state.withLock { $0.selfID = request.json["person_id"] as? String }
            return .json("204 No Content", Data())
        }
    }

    /// The names the server knows, and which of them is marked as the person using the app.
    var known: (names: [String], me: String?) {
        state.withLock { state in (state.people.map(\.name).sorted(), state.people.first { $0.id == state.selfID }?.name) }
    }

    /// - Parameter give: gives what the request is about to the person it names, or to nobody.
    private func name(_ request: Request, _ give: @Sendable (inout State, Examples.Person?) -> Void) -> StandInServer.Answer? {
        guard let asked = server.requests.last(where: { $0.contains("/v1/transcript?") }) else { return nil }
        let name = request.json["name"] as? String
        let (names, lines) = state.withLock { state in
            var person = state.people.first { $0.name.lowercased() == name?.lowercased() }
            if let name, person == nil {
                let new = Examples.Person(id: UUID().uuidString.lowercased(), name: name)
                state.people.append(new)
                answerAbout(new.id)
                person = new
            }
            give(&state, person)
            return (state.names, state.lines)
        }
        return Examples.conversation(for: Examples.query(of: asked), names: names, lines: lines).map { .json("200 OK", $0) }
    }

    private func answerAbout(_ id: String) {
        server.answer("PATCH /v1/people/\(id)") { [state] request in
            guard let name = request.json["name"] as? String else { return nil }
            return state.withLock { state in
                guard !state.people.contains(where: { $0.id != id && $0.name.lowercased() == name.lowercased() }) else {
                    return .json("409 Conflict", Examples.data("error-name-taken"))
                }
                state.people = state.people.map { $0.id == id ? .init(id: id, name: name) : $0 }
                state.names = state.names.mapValues { $0.id == id ? .init(id: id, name: name) : $0 }
                state.lines = state.lines.mapValues { $0?.id == id ? .init(id: id, name: name) : $0 }
                return Self.json(["person": ["id": id, "name": name]])
            }
        }
        server.answer("DELETE /v1/people/\(id)") { [state] (_: Request) in
            state.withLock { state in
                state.people.removeAll { $0.id == id }
                state.names = state.names.filter { $0.value.id != id }
                state.lines = state.lines.mapValues { $0?.id == id ? nil : $0 }
                if state.selfID == id { state.selfID = nil }
            }
            return .json("204 No Content", Data())
        }
    }

    private static func list(_ state: State) -> StandInServer.Answer {
        json([
            "people": state.people.sorted { $0.name < $1.name }.map { ["id": $0.id, "name": $0.name] },
            "self_id": state.selfID ?? NSNull(),
        ])
    }

    private static func json(_ answer: [String: Any]) -> StandInServer.Answer {
        .json("200 OK", try! JSONSerialization.data(withJSONObject: answer))
    }
}
