import Foundation
import PendantKit

extension SimulatedPendant {
    /// How much audio a full page holds, 1.44 seconds.
    public static let packetsPerPage = 72

    /// About 12 seconds of computer-generated speech in the pendant's audio format.
    public static let speech = Bundle.module.url(forResource: "speech", withExtension: "opuspackets").map(packets) ?? []

    /// The Opus packets in a file that holds each one after its length, two bytes with the low one first.
    public static func packets(in url: URL) -> [Data] {
        guard let file = try? Data(contentsOf: url) else { return [] }
        var packets: [Data] = []
        var cursor = 0
        while cursor + 2 <= file.count {
            let length = Int(file[cursor]) | Int(file[cursor + 1]) << 8
            packets.append(file.subdata(in: cursor + 2..<cursor + 2 + length))
            cursor += 2 + length
        }
        return packets
    }

    /// Pages holding the given audio, laid out the way the pendant stores it.
    public static func audioPages(_ packets: [Data], firstIndex: Int, startingAt start: Date) -> [Page] {
        return stride(from: 0, to: packets.count, by: packetsPerPage).enumerated().map { page, first in
            let milliseconds = start.timeIntervalSince1970 * 1000 + Double(first * 20)
            return self.page(firstIndex + page, startedAt: UInt64(milliseconds)) { writer in
                for (offset, packet) in packets[first..<min(first + packetsPerPage, packets.count)].enumerated() {
                    writer.message(3) {
                        $0.varint(1, UInt64(offset * 20))
                        $0.message(2) { $0.bytes(4, packet) }
                    }
                }
            }
        }
    }

    /// A page with a battery reading and no audio, like the ones written while idle.
    public static func telemetryPage(_ index: Int, at date: Date) -> Page {
        page(index, startedAt: UInt64(date.timeIntervalSince1970 * 1000)) {
            $0.message(3) { $0.message(6) { $0.varint(5, 82) } }
        }
    }

    public static func encryptedPage(_ index: Int, at date: Date) -> Page {
        page(index, startedAt: UInt64(date.timeIntervalSince1970 * 1000)) {
            $0.message(3) { $0.message(2) { $0.message(13) { $0.bytes(2, Data(repeating: 7, count: 40)) } } }
        }
    }

    /// Three conversations today and yesterday, with idle pages between them. The newest one has a pause.
    public static func demo(now: Date = .now, totalPages: Int = 95_232) -> SimulatedPendant {
        var pages: [Page] = []
        /// - Parameter parts: how often the speech is repeated before and after each pause of 4 minutes.
        func add(_ parts: [Int], _ hoursAgo: Double) {
            let start = now.addingTimeInterval(-hoursAgo * 3600)
            var next = start
            for repeats in parts {
                let audio = Array(repeatElement(speech, count: repeats).joined())
                pages += audioPages(audio, firstIndex: 100 + pages.count, startingAt: next)
                next += Double(audio.count) * 0.02 + 240
            }
            for minute in 0..<20 {
                pages.append(telemetryPage(100 + pages.count, at: start.addingTimeInterval(600 + Double(minute) * 60)))
            }
        }
        add([9], 26)
        add([3], 5)
        add([5, 10], 1)
        pages.append(telemetryPage(100 + pages.count, at: now))
        return SimulatedPendant(pages: pages, pageInterval: 0.03, totalPages: totalPages)
    }

    private static func page(_ index: Int, startedAt: UInt64, _ build: (inout ProtobufWriter) -> Void) -> Page {
        var writer = ProtobufWriter()
        writer.varint(1, startedAt)
        writer.varint(2, 1)
        build(&writer)
        return Page(index: index, body: writer.data)
    }
}
