import Foundation

/// One 4 KB page of the pendant's storage: audio mixed with battery, motion and log records.
struct FlashPage: Equatable, Sendable {
    /// Milliseconds on the pendant's clock when the page was started. This is time since
    /// boot, not a date, if the pendant had not been told the time.
    let startedAt: Int64
    let opusPackets: [Data]
    let encryptedChunks: Int

    static let packetDuration = 0.02

    init(_ body: Data) throws {
        let page = try ProtobufMessage(body)
        startedAt = Int64(page.int(1) ?? 0)
        var packets: [Data] = []
        var encrypted = 0
        for chunk in page.allBytes(3) {
            for audio in try ProtobufMessage(chunk).allBytes(2) {
                let audio = try ProtobufMessage(audio)
                packets += audio.allBytes(4).filter { !$0.isEmpty }
                encrypted += audio.allBytes(13).count
            }
        }
        opusPackets = packets
        encryptedChunks = encrypted
    }
}
