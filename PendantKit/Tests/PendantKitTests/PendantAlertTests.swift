import Testing
@testable import PendantKit

/// The intent is DESIGN.md's row at the top of Recordings: it shows only for the cases listed
/// there, and only the most urgent one.
struct PendantAlertTests {
    @Test(arguments: [PendantSnapshot.Link.searching, .connecting, .connected])
    func saysNothingWhenThereIsNothingToDo(link: PendantSnapshot.Link) {
        var pendant = PendantSnapshot()
        pendant.link = link
        // What a pendant said before its link dropped.
        pendant.sync = link == .connected ? .finished(SyncSummary(newPages: 12, missingPages: 0)) : .failed("The pendant disconnected.")
        pendant.isListening = true
        pendant.storage = storage(full: 80)
        #expect(pendant.alert == nil)
    }

    @Test func saysThatNobodyIsLookingForThePendant() {
        #expect(PendantSnapshot().alert == .notConnected)
    }

    @Test(arguments: [LinkProblem.bluetoothOff, .bluetoothNotAllowed, .bluetoothUnsupported, .pairingRefused, .pairingForgotten])
    func saysWhyThereIsNoLink(problem: LinkProblem) {
        var pendant = PendantSnapshot()
        pendant.link = .problem(problem)
        pendant.storage = storage(full: 90)
        #expect(pendant.alert == .link(problem))
    }

    @Test func putsTheMostUrgentFirst() {
        var pendant = PendantSnapshot()
        pendant.link = .connected
        pendant.isListening = false
        pendant.storage = storage(full: 81)
        pendant.sync = .finished(SyncSummary(newPages: 12, missingPages: 1))
        #expect(pendant.alert == .recordingOff)
        pendant.isListening = true
        #expect(pendant.alert == .storageNearlyFull(storage(full: 81)))
        pendant.storage = storage(full: 3)
        #expect(pendant.alert == .audioMissing)
        // From the stuck page plan: a counted miss says more, and red stays for storage above 80%.
        let heldUp = HeldUpAudio(
            oldestPage: 3, pages: 1, shape: .passedOver, syncs: 2, connections: 1,
            firstMissedAt: .now, lastMissedAt: .now, isEverythingElseSaved: true
        )
        pendant.heldUp = heldUp
        #expect(pendant.alert == .audioHeldUp(heldUp))
        pendant.storage = storage(full: 81)
        #expect(pendant.alert == .storageNearlyFull(storage(full: 81)))
        pendant.storage = storage(full: 3)
        pendant.sync = .failed("The pendant stopped responding.")
        #expect(pendant.alert == .syncFailed("The pendant stopped responding."))
        // Trying again takes the row away until there is an answer.
        pendant.sync = .running(done: 0, total: 0)
        #expect(pendant.alert == nil)
    }

    private func storage(full percent: Int) -> PendantStatus.Storage {
        PendantStatus.Storage(oldestPage: 0, newestPage: percent * 10 - 1, freePages: 1000 - percent * 10, totalPages: 1000)
    }
}
