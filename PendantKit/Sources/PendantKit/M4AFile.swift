import AVFoundation

public enum M4AFile {
    /// Makes an M4A file with AAC sound, which nearly every device plays, from the pendant's Opus packets.
    /// If it throws or is cancelled, no file is left.
    public static func write(_ packets: [Data], to url: URL) throws {
        let opus = url.appendingPathExtension("caf")
        defer { try? FileManager.default.removeItem(at: opus) }
        do {
            try OpusFile.write(packets, to: opus)
            try convert(opus, to: url)
        } catch {
            try? FileManager.default.removeItem(at: url)
            throw error
        }
    }

    private static func convert(_ opus: URL, to url: URL) throws {
        let source = try AVAudioFile(forReading: opus)
        let format = source.processingFormat
        let target = try AVAudioFile(forWriting: url, settings: [
            AVFormatIDKey: kAudioFormatMPEG4AAC,
            AVSampleRateKey: format.sampleRate,
            AVNumberOfChannelsKey: format.channelCount,
            AVEncoderAudioQualityKey: AVAudioQuality.high.rawValue,
        ])
        // Ten seconds at a time, so an hour of sound is never in memory at once.
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(format.sampleRate * 10)) else {
            throw CocoaError(.fileWriteUnknown)
        }
        while source.framePosition < source.length {
            try Task.checkCancellation()
            try source.read(into: buffer)
            try target.write(from: buffer)
        }
        // Its table of contents is written now. Without one nothing plays it.
        target.close()
        guard try AVAudioFile(forReading: url).length == source.length else { throw CocoaError(.fileWriteUnknown) }
    }
}
