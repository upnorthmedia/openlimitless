import CryptoKit
import Foundation
import Testing
@testable import PendantKit

/// contracts/recording-cases.json: the server has to read pages and group them into recordings
/// exactly as the phone does, or the phone cannot find the transcripts of its recordings. The
/// server's test_recording_cases.py runs the same cases.
struct RecordingCases: Decodable {
    struct Page: Decodable, CustomTestStringConvertible {
        let name: String
        let fixture: String?
        let body: String?
        let damaged: Bool?
        let startedAtMs: Int64?
        let packets: Int?
        let packetsSha256: String?
        let encrypted: Int?
        let audioFromMs: Int64?
        let audioToMs: Int64?

        var testDescription: String { name }
    }

    struct Grouping: Decodable, CustomTestStringConvertible {
        struct Page: Decodable {
            let pageIndex: Int
            let startedAtMs: UInt64
            let packets: Int
            let encrypted: Int?
            let audioAtMs: [UInt64]?
            let pendantId: String?
            let storageInstance: String?
        }

        struct Deleted: Decodable {
            let firstPage: Int
            let lastPage: Int
            let pendantId: String?
            let storageInstance: String?
        }

        struct Expected: Decodable {
            let firstPage: Int
            let lastPage: Int
            let startedAt: Date?
            let durationMs: Int
            let hasEncryptedAudio: Bool
            let pendantId: String?
            let storageInstance: String?
        }

        let name: String
        let pages: [Page]
        let deleted: [Deleted]?
        let recordings: [Expected]

        var testDescription: String { name }
    }

    let pendantId: String
    let storageInstance: String
    let pages: [Page]
    let recordings: [Grouping]

    static let shared: RecordingCases = {
        let file = URL(filePath: #filePath).appending(path: "../../../../contracts/recording-cases.json").standardized
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .iso8601
        return try! decoder.decode(RecordingCases.self, from: Data(contentsOf: file))
    }()

    func source(_ pendant: String?, _ storage: String?) -> PageStore.Source {
        PageStore.Source(deviceID: UInt64(pendant ?? pendantId)!, storageInstance: UInt64(storage ?? storageInstance)!)
    }
}

struct RecordingCasesTests {
    @Test(arguments: RecordingCases.shared.pages)
    func readsThePageAsTheServerDoes(page: RecordingCases.Page) throws {
        let body = try page.fixture.map { try realPage(Int($0)!).body } ?? hex(page.body!)
        if page.damaged == true {
            #expect(throws: ProtobufError.self) { try FlashPage(body) }
            return
        }
        let read = try FlashPage(body)
        #expect(read.startedAt == page.startedAtMs)
        #expect(read.opusPackets.count == page.packets)
        #expect(read.encryptedChunks == page.encrypted)
        #expect(read.audio.lowerBound == page.audioFromMs)
        #expect(read.audio.upperBound == page.audioToMs)
        guard let expected = page.packetsSha256 else { return }
        let hash = SHA256.hash(data: Data(read.opusPackets.joined()))
        #expect(hash.map { String(format: "%02x", $0) }.joined() == expected)
    }

    @Test(arguments: RecordingCases.shared.recordings)
    func makesTheRecordingsTheServerMakes(grouping: RecordingCases.Grouping) async throws {
        let cases = RecordingCases.shared
        let store = try PageStore(url: nil)
        // The store keeps no list of deletions. These cases have one copy of each page, in order, which
        // is how the store hands pages to the builder.
        var builder = RecordingBuilder()
        for range in grouping.deleted ?? [] {
            builder.deleted[cases.source(range.pendantId, range.storageInstance), default: []].append(range.firstPage...range.lastPage)
        }
        for page in grouping.pages {
            var writer = ProtobufWriter()
            writer.varint(1, page.startedAtMs)
            let count = page.packets + (page.encrypted ?? 0)
            for (position, time) in (page.audioAtMs ?? (0..<count).map { UInt64($0 * 20) }).enumerated() {
                writer.message(3) {
                    $0.varint(1, time)
                    $0.message(2) {
                        if position < page.packets {
                            $0.bytes(4, Data([0xb8]))
                        } else {
                            $0.message(13) { $0.bytes(2, Data([7])) }
                        }
                    }
                }
            }
            let copy = StoredPage(session: 1, run: 1, index: page.pageIndex, body: writer.data)
            let source = cases.source(page.pendantId, page.storageInstance)
            try await store.save([copy], from: source)
            let read = try FlashPage(writer.data)
            builder.add(RecordingBuilder.Page(
                source: source, index: page.pageIndex, startedAt: Int64(page.startedAtMs), packets: read.opusPackets.count,
                encryptedChunks: read.encryptedChunks, audio: read.audio
            ))
        }

        let expected = grouping.recordings.map { recording in
            [
                "\(cases.source(recording.pendantId, recording.storageInstance))",
                "\(recording.firstPage)...\(recording.lastPage)",
                "\(recording.startedAt.map { Int($0.timeIntervalSince1970) } ?? 0)",
                "\(recording.durationMs) ms",
                "encrypted: \(recording.hasEncryptedAudio)",
            ]
        }
        let recordings = grouping.deleted == nil ? try await store.recordings() : builder.finish()
        let made = recordings.map { recording in
            [
                "\(recording.source)",
                "\(recording.pages)",
                "\(recording.startedAt.map { Int($0.timeIntervalSince1970) } ?? 0)",
                "\(Int((recording.duration * 1000).rounded())) ms",
                "encrypted: \(recording.hasEncryptedAudio)",
            ]
        }
        #expect(made == expected)
    }
}
