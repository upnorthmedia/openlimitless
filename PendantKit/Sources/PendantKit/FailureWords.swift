/// Why a sync failed, in words for the screen.
///
/// A `StorageError` ends in the database's own words, which tell nobody what to do. It belongs to
/// the freeing code, so it is reworded here, on the way to the screen, which also covers the
/// messages already saved in the sync history.
public struct FailureWords: Equatable, Sendable {
    public let title: String
    /// What to do about it, when the title doesn't say.
    public let advice: String?

    public init(_ message: String) {
        if let storage = StorageError(message: "").errorDescription, message.hasPrefix(storage) {
            title = "Could not save recordings"
            advice = "Your pendant keeps what isn't saved yet. Check that this iPhone has free space, then sync again."
        } else {
            title = message
            advice = nil
        }
    }

    /// Both, where there is room for only one piece of text.
    public var sentence: String { advice.map { "\(title). \($0)" } ?? title }
}
