import Foundation

/// One 4 KB page of the pendant's storage: audio mixed with battery, motion and log records.
struct FlashPage: Equatable, Sendable {
    /// Milliseconds on the pendant's clock when the page was started. This is time since
    /// boot, not a date, if the pendant had not been told the time.
    let startedAt: Int64
    let opusPackets: [Data]
    let encryptedChunks: Int
    /// Milliseconds from the start of the page to its first sound and to the end of its last. The
    /// pendant can start a page and store minutes of quiet in it before anyone speaks. The first can
    /// be just below 0. Both are 0 without any audio.
    let audio: Range<Int64>

    static let packetDuration = 0.02
    /// A page covers a few minutes. A time further into it than this is damage.
    private static let longest: Int64 = 60 * 60 * 1000

    init(_ body: Data) throws {
        let page = try ProtobufMessage(body)
        startedAt = Int64(page.int(1) ?? 0)
        var packets: [Data] = []
        var encrypted = 0
        var times: [Int64] = []
        for chunk in page.allBytes(3) {
            let chunk = try ProtobufMessage(chunk)
            let before = packets.count + encrypted
            for audio in chunk.allBytes(2) {
                let audio = try ProtobufMessage(audio)
                packets += audio.allBytes(4).filter { !$0.isEmpty }
                encrypted += audio.allBytes(13).count
            }
            let time = Int64(chunk.int(1) ?? 0)
            if packets.count + encrypted > before, (-Self.longest...Self.longest).contains(time) { times.append(time) }
        }
        opusPackets = packets
        encryptedChunks = encrypted
        audio = if let first = times.min(), let last = times.max() {
            first..<last + Int64(Self.packetDuration * 1000)
        } else {
            0..<0
        }
    }
}
