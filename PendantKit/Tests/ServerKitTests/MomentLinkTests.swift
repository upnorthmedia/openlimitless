import Foundation
import ServerKit
import Testing

/// The intent is the approved idea "Send an action item to Apple Reminders": the reminder's link opens the
/// moment the item was said, for as long as the reminder is kept.
struct MomentLinkTests {
    // The numbers are the largest a pendant can have, which a signed number would not hold.
    private let link = MomentLink(
        recording: RecordingKey(pendantId: .max, storageInstance: 9_223_372_036_854_775_808, firstPage: 100), milliseconds: 8280
    )
    private let text = "wordfob://recording/18446744073709551615/9223372036854775808/100/8280/"

    /// Typed out, because reminders made by earlier versions hold it like this.
    @Test func keepsTheFormThatRemindersHold() {
        #expect(link.url.absoluteString == text)
        #expect(MomentLink(URL(string: text)!) == link)
    }

    /// What Reminders opened after "Ask 7264" was typed where it puts the cursor.
    @Test func leadsToTheSameMomentWithWordsTypedBehindIt() {
        #expect(MomentLink(URL(string: text + "Ask")!) == link)
    }

    @Test(arguments: [
        "wordfob://pair?server=https%3A%2F%2Frecorder.example.com&code=Kx_7-Qw",
        "https://recording/81/7/100/8280/",
        "wordfob://recording/81/7/100",
        "wordfob://recording/81/7/first/8280/",
        "wordfob://recording/81/7/100/-1/",
    ])
    func leavesOtherLinksAlone(text: String) {
        #expect(MomentLink(URL(string: text)!) == nil)
    }
}
