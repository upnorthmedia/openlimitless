import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

/// The intent is the owner's ask that a transcript shows the actual time of what was said. A recording's
/// audio leaves out the pauses, so the time comes from the pages, whose own clocks are typed here.
struct RecordingTimesTests {
    /// 9 pages, the last one shorter: 11.74 seconds.
    private let speech = SimulatedPendant.speech

    private func recording(_ pages: [SimulatedPendant.Page]) async throws -> Recording {
        let store = try PageStore(url: nil)
        try await store.save(pages.map(stored), from: source)
        let recordings = try await store.recordings()
        try #require(recordings.count == 1)
        return recordings[0]
    }

    /// Seconds from `start` to when the sound at each place was recorded, to the nearest tenth.
    private func times(_ recording: Recording, at places: [Int]) -> [Double?] {
        places.map { place in recording.date(at: place).map { ($0.timeIntervalSince(start) * 10).rounded() / 10 } }
    }

    @Test func countsThePauseBetweenTwoPages() async throws {
        let pages = SimulatedPendant.audioPages(speech, firstIndex: 0, startingAt: start)
            + SimulatedPendant.audioPages(speech, firstIndex: 9, startingAt: start + 251.74)
        // 11.5 seconds is still before the 4 minutes of quiet.
        #expect(times(try await recording(pages), at: [0, 4680, 11_500, 11_740, 16_420]) == [0, 4.7, 11.5, 251.7, 256.4])
    }

    /// Measured in 72 joins of made-up speech: 28 first words came too early from Whisper, all but 6 by at
    /// most 200 ms, and 33 from Parakeet, all by less than that.
    @Test func aWordHeardJustBeforeAPauseEndsWasSaidAfterIt() async throws {
        let pages = SimulatedPendant.audioPages(speech, firstIndex: 0, startingAt: start)
            + SimulatedPendant.audioPages(speech, firstIndex: 9, startingAt: start + 251.74)
        #expect(times(try await recording(pages), at: [11_540]) == [251.7])
    }

    @Test func countsAPageThatNeverArrived() async throws {
        var pages = SimulatedPendant.audioPages(speech, firstIndex: 0, startingAt: start)
        // It held the sound from 5.76 to 7.2 seconds.
        pages.remove(at: 4)
        #expect(times(try await recording(pages), at: [4680, 5760, 9800]) == [4.7, 7.2, 11.2])
    }

    /// As in captured page 3936: 36 seconds into it comes one packet, and page 3937 goes on from there.
    @Test func countsTheQuietInsideAPage() async throws {
        var page = ProtobufWriter()
        page.varint(1, UInt64(start.timeIntervalSince1970 * 1000))
        for (packet, time) in zip(speech, (0..<50).map { UInt64($0 * 20) } + [180_000]) {
            page.message(3) {
                $0.varint(1, time)
                $0.message(2) { $0.bytes(4, packet) }
            }
        }
        let pages = [SimulatedPendant.Page(index: 0, body: page.data)]
            + SimulatedPendant.audioPages(Array(speech.dropFirst(51)), firstIndex: 1, startingAt: start + 180.02)
        #expect(times(try await recording(pages), at: [500, 1000, 1020, 5000]) == [0.5, 180, 180, 184])
    }

    @Test func followsAClockThatWasSetBackALittle() async throws {
        let pages = SimulatedPendant.audioPages(speech, firstIndex: 0, startingAt: start)
            + SimulatedPendant.audioPages(speech, firstIndex: 9, startingAt: start - 108.26)
        #expect(times(try await recording(pages), at: [4680, 11_740, 16_420]) == [4.7, -108.3, -103.6])
    }

    @Test func knowsNoTimeWhenThePendantDidNot() async throws {
        let pages = SimulatedPendant.audioPages(speech, firstIndex: 0, startingAt: Date(timeIntervalSince1970: 60))
        #expect(times(try await recording(pages), at: [0, 4680]) == [nil, nil])
    }
}
