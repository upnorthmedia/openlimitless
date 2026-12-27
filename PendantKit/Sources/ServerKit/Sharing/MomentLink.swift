import Foundation

/// Opens a recording in this app at the second something was said:
/// `wordfob://recording/<pendant>/<storage>/<first page>/<milliseconds>/`.
///
/// People keep these in their reminders, so a link that was ever given out has to go on working. It
/// says which recording and where in it, and nothing of what was said.
///
/// Reminders puts the cursor right behind the link when somebody changes the words, and takes what they
/// type there for a part of it. The slash at the end keeps that apart from the numbers.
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
            link.scheme?.lowercased() == "wordfob", link.host == "recording"
        else { return nil }
        let parts = link.path.split(separator: "/", omittingEmptySubsequences: false).dropFirst()
        guard
            parts.count >= 4, let pendant = UInt64(parts[1]), let storage = UInt64(parts[2]), let page = Int(parts[3]),
            let milliseconds = Int(parts[4]), milliseconds >= 0
        else { return nil }
        self.init(recording: RecordingKey(pendantId: pendant, storageInstance: storage, firstPage: page), milliseconds: milliseconds)
    }

    public var url: URL {
        URL(string: "wordfob://recording/\(recording.pendantId)/\(recording.storageInstance)/\(recording.firstPage)/\(milliseconds)/")!
    }
}
