import Foundation
import PendantSimulator
import Testing
@testable import PendantKit
import TestSupport

/// The intent is the first version's word timestamps: "so you can tap a word to hear it". The words
/// and times are those the server's speech recognizer gave the simulated pendant's own speech.
@MainActor
struct RecordingPlayerTests {
    @Test func goesToEachWordWithinOnePacket() throws {
        let url = Scratch.run.root.appending(path: "\(UUID().uuidString).caf")
        defer { try? FileManager.default.removeItem(at: url) }
        try OpusFile.write(SimulatedPendant.speech, to: url)
        let player = try RecordingPlayer(contentsOf: url)
        let starts = try wordStarts()
        #expect(starts.count > 30)
        for start in starts.reversed() {
            player.seek(to: Double(start) / 1000)
            #expect(abs(player.milliseconds - start) <= 20)
        }
    }

    @Test func staysInsideTheRecording() throws {
        let url = Scratch.run.root.appending(path: "\(UUID().uuidString).caf")
        defer { try? FileManager.default.removeItem(at: url) }
        try OpusFile.write(SimulatedPendant.speech, to: url)
        let player = try RecordingPlayer(contentsOf: url)
        player.seek(to: 11)
        player.seek(to: 11 + 15)
        // The speech is 587 packets of 20 ms. Its very end would start over at 0.
        #expect(player.milliseconds == 11720)
        player.seek(to: 5 - 15)
        #expect(player.milliseconds == 0)
    }

    private func wordStarts() throws -> [Int] {
        struct Answer: Decodable {
            struct Transcript: Decodable { let segments: [Segment] }
            struct Segment: Decodable { let words: [Word] }
            struct Word: Decodable { let s: Int }
            let transcript: Transcript
        }
        let example = URL(filePath: #filePath).appending(path: "../../../../docs/api/examples/transcript.json").standardized
        return try JSONDecoder().decode(Answer.self, from: Data(contentsOf: example)).transcript.segments.flatMap { $0.words.map(\.s) }
    }
}
