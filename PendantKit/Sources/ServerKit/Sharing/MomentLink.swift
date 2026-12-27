import Foundation

/// Opens a recording in this app at the second something was said:
/// `wordfob://recording/<pendant>/<storage>/<first page>?at=<milliseconds>`.
///
/// People keep these in their reminders, so a link that was ever given out has to go on working. It
/// says which recording and where in it, and nothing of what was said.
public struct MomentLink: Hashable, Sendable {
    public let recording: RecordingKey
    /// From the start of the recording's audio.
    public let milliseconds: Int

    public init(recording: RecordingKey, milliseconds: Int) {
        self.recording = recording
        self.milliseconds = milliseconds
    }

    /// Nil when the link is for something else, such as pairing.
    public init?(_ url: URL) {
        guard
            let link = URLComponents(url: url, resolvingAgainstBaseURL: false),
            link.scheme?.lowercased() == "wordfob", link.host == "recording",
            let at = link.queryItems?.first(where: { $0.name == "at" })?.value.flatMap(Int.init), at >= 0
        else { return nil }
        let key = link.path.split(separator: "/", omittingEmptySubsequences: false).dropFirst()
        guard key.count == 3, let pendant = UInt64(key[1]), let storage = UInt64(key[2]), let page = Int(key[3]) else { return nil }
        self.init(recording: RecordingKey(pendantId: pendant, storageInstance: storage, firstPage: page), milliseconds: at)
    }

    public var url: URL {
        URL(string: "wordfob://recording/\(recording.pendantId)/\(recording.storageInstance)/\(recording.firstPage)?at=\(milliseconds)")!
    }
}
