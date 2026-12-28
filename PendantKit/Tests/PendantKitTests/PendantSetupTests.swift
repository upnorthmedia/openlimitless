import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

private let paired = UUID(uuidString: "1B6C2D7E-5A0F-4E39-8C11-90D2A7F3E604")!

/// The app's settings, kept between starts of the app and gone after the test.
private final class Phone {
    let defaults: UserDefaults
    private let suite = "PendantSetupTests.\(UUID().uuidString)"

    /// - Parameter pendant: One the app paired with before accessory setup existed.
    init(pairedWith pendant: UUID? = nil) {
        defaults = UserDefaults(suiteName: suite)!
        BluetoothTransport.setKnownPendant(pendant, in: defaults)
    }

    deinit { defaults.removePersistentDomain(forName: suite) }

    @MainActor func startApp(_ accessories: any AccessoryList, movesKnownPendant: Bool = true) -> PendantSetup {
        PendantSetup(
            accessories: accessories, movesKnownPendant: movesKnownPendant, defaults: defaults,
            patience: .milliseconds(200)
        )
    }

    var pendant: UUID? { BluetoothTransport.knownPendant(in: defaults) }
}

/// The intent, from the roadmap's Force-quit relaunch: a paired pendant moves into the system's
/// list of accessories without being paired again, and when that fails the app connects as it did
/// before and says what that costs.
@MainActor struct PendantSetupTests {
    @Test(arguments: [SimulatedAccessories.Answer.setsUp, .setsUpUnseen])
    func movesAPairedPendantOnce(answer: SimulatedAccessories.Answer) async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(answer)
        let setup = phone.startApp(accessories)
        #expect(setup.isDue)
        #expect(setup.problem == nil)

        #expect(await setup.run())
        #expect(accessories.requests == [.move(paired)])
        #expect(phone.pendant == paired)
        #expect(setup.problem == nil)

        let restarted = phone.startApp(accessories)
        #expect(!restarted.isDue)
        #expect(await restarted.run())
        #expect(accessories.requests == [.move(paired)])
    }

    @Test(arguments: [SimulatedAccessories.Answer.closed, .refused, .silent])
    func connectsAsBeforeWhenAPairedPendantIsNotMoved(answer: SimulatedAccessories.Answer) async {
        let phone = Phone(pairedWith: paired)
        let setup = phone.startApp(SimulatedAccessories(answer, .setsUp))

        #expect(await setup.run())
        #expect(phone.pendant == paired)
        #expect(setup.problem == .stopsWhenSwipedAway)
        #expect(!setup.isDue)

        #expect(await setup.run())
        #expect(setup.problem == nil)
    }

    @Test func connectsAsBeforeWhenTheSystemNeverAnswers() async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.setsUp, activates: false)
        let setup = phone.startApp(accessories)

        #expect(await setup.run())
        #expect(accessories.requests.isEmpty)
        #expect(setup.problem == .stopsWhenSwipedAway)
    }

    /// Apple calls moving a one-time step and says not to keep asking. A refusal is no answer:
    /// iOS also gives one while something else is on screen.
    @Test(arguments: [(SimulatedAccessories.Answer.closed, false), (.silent, false), (.refused, true)])
    func asksUnpromptedOnlyUntilItIsAnswered(answer: SimulatedAccessories.Answer, asksAgain: Bool) async {
        let phone = Phone(pairedWith: paired)
        _ = await phone.startApp(SimulatedAccessories(answer)).run()

        let restarted = phone.startApp(SimulatedAccessories(answer))
        #expect(restarted.isDue == asksAgain)
        #expect(restarted.problem == (asksAgain ? nil : .stopsWhenSwipedAway))
    }

    /// The approved plan's lock: "nothing shows before unlock", and the system's sheet lies over everything the
    /// app shows.
    @Test func waitsWithTheSheetWhileTheAppIsLocked() async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.setsUp)
        let setup = phone.startApp(accessories)
        var isLocked = true
        setup.mayShowSheet = { !isLocked }
        #expect(await setup.run(), "It connects without the setup, so that recordings keep arriving.")
        #expect(accessories.requests.isEmpty)
        #expect(setup.isDue)

        isLocked = false
        #expect(await setup.run())
        #expect(accessories.requests == [.move(paired)])
        #expect(!setup.isDue)
    }

    /// From the same words. An unlock and the app coming to the front both offer the setup, and somebody who closed
    /// the sheet would see it again at once.
    @Test func offersTheSheetToOneOfTwoThatAskTogether() async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.closed)
        let setup = phone.startApp(accessories)
        #expect(setup.takeOffer())
        #expect(!setup.takeOffer())

        // Locked again before the sheet was up, so nobody has seen it.
        setup.mayShowSheet = { false }
        #expect(await setup.run())
        #expect(!setup.takeOffer())
        setup.mayShowSheet = { true }
        #expect(setup.takeOffer())
        #expect(await setup.run())
        #expect(accessories.requests == [.move(paired)])
        #expect(!setup.takeOffer())
    }

    @Test func noticesAMoveThatFinishesLate() async throws {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.silent)
        let setup = phone.startApp(accessories)
        _ = await setup.run()
        #expect(setup.problem == .stopsWhenSwipedAway)

        accessories.finishLate(.move(paired))
        #expect(setup.problem == nil)
    }

    /// Before iOS 26 a set-up pendant is started again for no more than any other.
    @Test func leavesAPairedPendantAloneBeforeIOS26() {
        let phone = Phone(pairedWith: paired)
        let setup = phone.startApp(SimulatedAccessories(.setsUp), movesKnownPendant: false)
        #expect(setup.hasPendant)
        #expect(!setup.isDue)
        #expect(setup.problem == nil)
    }

    @Test func addsANewPendant() async {
        let phone = Phone()
        let accessories = SimulatedAccessories(.setsUp)
        let setup = phone.startApp(accessories)
        #expect(!setup.hasPendant)
        #expect(!setup.isDue)

        #expect(await setup.run())
        #expect(accessories.requests == [.add])
        #expect(phone.pendant == SimulatedAccessories.pendant)
        #expect(setup.problem == nil)
    }

    @Test func connectsToNothingWhenThePersonPicksNoPendant() async {
        let phone = Phone()
        let setup = phone.startApp(SimulatedAccessories(.closed))
        #expect(await !setup.run())
        #expect(phone.pendant == nil)
        #expect(setup.problem == nil)
    }

    @Test func looksForANewPendantAsBeforeWhenTheSheetDoesNotOpen() async {
        let setup = Phone().startApp(SimulatedAccessories(.refused))
        #expect(await setup.run())
        #expect(setup.problem == .sheetDidNotOpen)
    }

    @Test func forgetsAPendantRemovedInSettings() async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.setsUp)
        let setup = phone.startApp(accessories)
        _ = await setup.run()
        var removals = 0
        setup.pendantRemoved = { removals += 1 }

        await setup.forgetIfRemoved()
        #expect(phone.pendant == paired)

        accessories.remove(paired)
        #expect(phone.pendant == nil)
        #expect(removals == 1)
    }

    @Test func forgetsAPendantRemovedWhileTheAppWasNotRunning() async {
        let phone = Phone(pairedWith: paired)
        let accessories = SimulatedAccessories(.setsUp)
        _ = await phone.startApp(accessories).run()
        accessories.remove(paired, isNoticed: false)

        let restarted = phone.startApp(accessories)
        #expect(phone.pendant == paired)
        await restarted.forgetIfRemoved()
        #expect(phone.pendant == nil)
    }

    /// iOS refuses the sheet while the app holds Bluetooth.
    @Test func holdsNoLinkWhileTheSheetIsUp() async throws {
        let folder = Folder()
        let link = Link()
        let session = PendantSession(
            transport: link, store: try PageStore(url: folder.database),
            history: SyncHistory(url: folder.url.appending(path: "sync-history.json"))
        )
        let phone = Phone(pairedWith: paired)
        let setup = phone.startApp(Sheet(link: link))
        await session.connect()

        await session.connect(settingUp: setup)
        #expect(link.log == ["start", "stop", "sheet", "start"])
        #expect(phone.pendant == paired)
    }
}

/// Notes in one list when the link is started and stopped and when the sheet is asked for.
private final class Link: PendantTransport, @unchecked Sendable {
    let events = AsyncStream<TransportEvent> { _ in }
    private let lock = NSLock()
    private var entries: [String] = []

    var log: [String] { lock.withLock { entries } }
    func note(_ entry: String) { lock.withLock { entries.append(entry) } }
    func start() { note("start") }
    func stop() { note("stop") }
    func send(_ data: Data) {}
}

@MainActor private final class Sheet: AccessoryList {
    let link: Link
    let identifiers: Set<UUID> = []

    init(link: Link) { self.link = link }

    func activate(_ handler: @escaping @MainActor (AccessoryEvent) -> Void) { Task { handler(.activated) } }

    func showSheet(_ request: AccessoryRequest, refused: @escaping @MainActor () -> Void) {
        link.note("sheet")
        refused()
    }
}
