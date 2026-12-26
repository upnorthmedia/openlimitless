import AVFoundation
import PendantSimulator
import Testing
@testable import PendantKit

/// The intent is the roadmap's "Export from the iPhone": sound as M4A, which other programs open.
struct M4AFileTests {
    private let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
    private var url: URL { folder.appending(path: "sound.m4a") }

    init() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    @Test func holdsTheWholeRecording() async throws {
        defer { try? FileManager.default.removeItem(at: folder) }
        // Longer than what is converted at a time.
        let packets = Array(repeatElement(SimulatedPendant.speech, count: 3).joined())
        try M4AFile.write(packets, to: url)
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path) == ["sound.m4a"])

        let asset = AVURLAsset(url: url)
        #expect(try await asset.load(.isPlayable))
        // Three times 587 packets of 20 ms.
        #expect(try await asset.load(.duration).seconds == 35.22)
        let track = try #require(try await asset.loadTracks(withMediaType: .audio).first)
        #expect(try await track.load(.formatDescriptions).map(\.mediaSubType) == [.mpeg4AAC])

        // The same sound at the same moment: alike would be 1, and unrelated or shifted sound near 0.
        let opus = folder.appending(path: "sound.caf")
        try OpusFile.write(packets, to: opus)
        let (source, exported) = (try samples(in: opus), try samples(in: url))
        #expect(alike(source[...], exported[...]) > 0.95)
        #expect(alike(source.suffix(16_000 * 10), exported.suffix(16_000 * 10)) > 0.95)
    }

    @Test func leavesNothingWhenItIsCancelled() async throws {
        defer { try? FileManager.default.removeItem(at: folder) }
        let url = url
        let writing = Task {
            withUnsafeCurrentTask { $0?.cancel() }
            try M4AFile.write(SimulatedPendant.speech, to: url)
        }
        await #expect(throws: CancellationError.self) { try await writing.value }
        #expect(try FileManager.default.contentsOfDirectory(atPath: folder.path) == [])
    }

    private func samples(in url: URL) throws -> [Float] {
        let file = try AVAudioFile(forReading: url)
        let buffer = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)))
        while file.framePosition < file.length {
            let part = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 16_000))
            try file.read(into: part)
            let start = Int(buffer.frameLength)
            for frame in 0..<Int(part.frameLength) { buffer.floatChannelData![0][start + frame] = part.floatChannelData![0][frame] }
            buffer.frameLength += part.frameLength
        }
        return Array(UnsafeBufferPointer(start: buffer.floatChannelData![0], count: Int(buffer.frameLength)))
    }

    private func alike(_ one: ArraySlice<Float>, _ other: ArraySlice<Float>) -> Float {
        func product(_ a: ArraySlice<Float>, _ b: ArraySlice<Float>) -> Float { zip(a, b).reduce(0) { $0 + $1.0 * $1.1 } }
        return product(one, other) / (product(one, one) * product(other, other)).squareRoot()
    }
}
