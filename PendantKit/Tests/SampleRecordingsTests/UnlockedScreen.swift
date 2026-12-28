import Foundation
import Testing

extension Trait where Self == ConditionTrait {
    /// For a test that reads back what this iPhone saved of the transcripts. ServerKit saves them with complete
    /// file protection, which a Mac refuses to write while its screen is locked.
    static var needsUnlockedScreen: Self {
        .disabled(
            if: refusesProtectedWrites,
            "Needs an unlocked screen: it reads back a file with complete protection, which this Mac refuses to write now."
        )
    }
}

/// An ordinary write has to work, so that a folder nothing can be written to isn't taken for a locked screen.
private let refusesProtectedWrites: Bool = {
    let file = URL.temporaryDirectory.appending(path: UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: file) }
    guard (try? Data().write(to: file, options: .atomic)) != nil else { return false }
    do {
        try Data().write(to: file, options: [.atomic, .completeFileProtection])
        return false
    } catch CocoaError.fileWriteNoPermission {
        return true
    } catch {
        return false
    }
}()
