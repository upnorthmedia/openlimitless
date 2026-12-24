import AudioToolbox
import Foundation

public enum OpusFile {
    public struct WriteError: Error, LocalizedError {
        let status: OSStatus
        public var errorDescription: String? { "Could not prepare the audio for playback (\(status))." }
    }

    /// Wraps the pendant's Opus packets (16 kHz mono, 20 ms each) in a CAF file without
    /// re-encoding. AVFoundation plays the result directly.
    public static func write(_ packets: [Data], to url: URL) throws {
        var format = AudioStreamBasicDescription(
            mSampleRate: 16_000, mFormatID: kAudioFormatOpus, mFormatFlags: 0,
            mBytesPerPacket: 0, mFramesPerPacket: 320, mBytesPerFrame: 0,
            mChannelsPerFrame: 1, mBitsPerChannel: 0, mReserved: 0
        )
        var file: AudioFileID?
        try check(AudioFileCreateWithURL(url as CFURL, kAudioFileCAFType, &format, .eraseFile, &file))
        guard let file else { return }
        do {
            var body = Data()
            var descriptions: [AudioStreamPacketDescription] = []
            for packet in packets {
                descriptions.append(AudioStreamPacketDescription(
                    mStartOffset: Int64(body.count), mVariableFramesInPacket: 0, mDataByteSize: UInt32(packet.count)
                ))
                body.append(packet)
            }
            if !packets.isEmpty {
                var count = UInt32(packets.count)
                try check(body.withUnsafeBytes {
                    AudioFileWritePackets(file, false, UInt32($0.count), descriptions, 0, &count, $0.baseAddress!)
                })
            }
        } catch {
            AudioFileClose(file)
            throw error
        }
        // The packet table is written on close, so a failure here means an unplayable file.
        try check(AudioFileClose(file))
    }

    private static func check(_ status: OSStatus) throws {
        guard status == noErr else { throw WriteError(status: status) }
    }
}
