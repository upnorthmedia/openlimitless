import Foundation
import Testing
@testable import PendantKit
import TestSupport

/// The intent is DESIGN.md's rule that no raw error is shown on its own, and that a save that
/// failed says what to do.
struct FailureWordsTests {
    @Test func aFailedSaveSaysWhatToDoInsteadOfTheDatabasesWords() throws {
        // A real error from the store: the database can't be opened where a folder is.
        let error = #expect(throws: StorageError.self) { try PageStore(url: Scratch.run.root) }
        let words = FailureWords(try #require(error).localizedDescription)
        #expect(words.title == "Could not save recordings")
        #expect(words.advice?.contains("then sync again") == true)
        #expect(!words.sentence.contains(try #require(error).message), "\(words.sentence)")
    }

    @Test func otherFailuresKeepTheirOwnWords() {
        let words = FailureWords("The pendant stopped responding. Try syncing again.")
        #expect(words.sentence == "The pendant stopped responding. Try syncing again.")
        #expect(words.advice == nil)
    }
}
