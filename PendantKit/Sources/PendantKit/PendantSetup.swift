import Foundation
import Observation
import os

/// What the system says about the accessories set up for this app.
public enum AccessoryEvent: Equatable, Sendable {
    /// `identifiers` can be read and the sheet asked for.
    case activated
    /// Nothing more comes, and the sheet cannot be asked for again until the app restarts.
    case ended
    case sheetShown
    case sheetClosed
    case moved
    case added(UUID)
    case removed(UUID)
}

public enum AccessoryRequest: Equatable, Sendable {
    /// Looks for a pendant nearby and sets up the one the person picks.
    case add
    /// Takes over a pendant this iPhone is already paired with, without pairing again.
    case move(UUID)
}

/// The system's list of accessories set up for this app, and the sheet that adds to it:
/// AccessorySetupKit on a phone, or a stand-in.
@MainActor public protocol AccessoryList: AnyObject {
    /// The pendants set up for this app, by their Bluetooth identifier.
    var identifiers: Set<UUID> { get }
    func activate(_ handler: @escaping @MainActor (AccessoryEvent) -> Void)
    /// - Parameter refused: Called if the sheet will not show. The system can also do nothing at all.
    func showSheet(_ request: AccessoryRequest, refused: @escaping @MainActor () -> Void)
}

/// Sets the pendant up as one of the app's accessories. From iOS 26 that is what makes iOS
/// start the app again for the pendant after someone swipes the app away.
///
/// iOS refuses the sheet while the app has a `CBCentralManager` and permission to use
/// Bluetooth, so whoever calls `run` stops the transport first and starts it afterwards.
@MainActor @Observable
public final class PendantSetup {
    public enum Problem: Equatable, Sendable {
        /// The pendant is connected the way it was before accessory setup existed, which works
        /// until the app is swiped away.
        case stopsWhenSwipedAway
        /// The sheet that adds a pendant never showed, so the app looks for one as it did
        /// before accessory setup existed.
        case sheetDidNotOpen
    }

    public private(set) var problem: Problem?
    public private(set) var isRunning = false
    /// Called when the person has the system forget the pendant.
    @ObservationIgnored public var pendantRemoved: () -> Void = {}
    /// Asked right before the sheet goes up, which lies over whatever the app shows, such as its lock.
    @ObservationIgnored public var mayShowSheet: () -> Bool = { true }

    private enum Step { case shown, closed, moved, refused, silence }

    private static let setUpKey = "setUpPendantIdentifier"
    private static let offeredKey = "hasOfferedPendantSetup"
    private static let log = Logger(subsystem: "PendantKit", category: "setup")

    @ObservationIgnored private let accessories: any AccessoryList
    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored private let movesKnownPendant: Bool
    @ObservationIgnored private let patience: Duration
    /// Nil until the system answers.
    @ObservationIgnored private var isActive: Bool?
    @ObservationIgnored private var hasRun = false
    @ObservationIgnored private var steps: AsyncStream<Step>.Continuation?

    /// - Parameters:
    ///   - movesKnownPendant: Whether a pendant that is already paired gains anything from
    ///     being set up. It does from iOS 26.
    ///   - patience: How long the system may take to answer before it counts as not answering.
    public init(
        accessories: any AccessoryList, movesKnownPendant: Bool, defaults: UserDefaults = .standard,
        patience: Duration = .seconds(5)
    ) {
        self.accessories = accessories
        self.movesKnownPendant = movesKnownPendant
        self.defaults = defaults
        self.patience = patience
        refresh()
        accessories.activate { [weak self] in self?.handle($0) }
    }

    /// The paired pendant has never been offered to the system. The person has to be looking
    /// at the app for that, so a start in the background goes ahead without it.
    public var isDue: Bool { isIncomplete && !hasRun && !defaults.bool(forKey: Self.offeredKey) }

    /// Whether to go on to `run` without being asked. Only one caller gets a yes: an unlock and the app coming to
    /// the front happen together, and both offer the setup.
    public func takeOffer() -> Bool {
        guard isDue, mayShowSheet() else { return false }
        hasRun = true
        return true
    }

    /// Whether the app has a pendant to connect to. Until then, `run` adds one.
    public var hasPendant: Bool { known != nil }

    /// Reads again whether a pendant is connected without having been set up.
    public func refresh() {
        if isIncomplete {
            problem = isDue ? nil : .stopsWhenSwipedAway
        } else if known != nil {
            problem = nil
        }
    }

    /// Forgets a pendant that was removed in Settings while the app was not running. Only for
    /// when the person is looking at the app: a locked phone may not have the list to hand.
    public func forgetIfRemoved() async {
        guard isSetUp, await waitUntilActive(), !isRunning, let known, isSetUp,
              !accessories.identifiers.contains(known) else { return }
        forget()
    }

    /// Shows the system's sheet if the pendant still needs it, and returns when it is over.
    /// - Returns: Whether to connect. False if the person chose no pendant, or had no chance to.
    public func run() async -> Bool {
        guard !isRunning else { return false }
        isRunning = true
        hasRun = true
        problem = nil
        defer { isRunning = false }
        var sheetOpened = false
        if await waitUntilActive() {
            let isListed = known.map(accessories.identifiers.contains) ?? !accessories.identifiers.isEmpty
            guard isListed || mayShowSheet() else {
                // Not over, so it stays due.
                hasRun = false
                refresh()
                return hasPendant
            }
            sheetOpened = if isListed { true } else { await showSheet(known.map(AccessoryRequest.move) ?? .add) }
        } else {
            Self.log.error("The accessory session did not start")
        }
        takeOver()
        refresh()
        if !hasPendant, !sheetOpened { problem = .sheetDidNotOpen }
        Self.log.notice("Setup ended. Set up: \(self.isSetUp), sheet opened: \(sheetOpened)")
        return hasPendant || !sheetOpened
    }

    private var known: UUID? { BluetoothTransport.knownPendant(in: defaults) }
    private var isSetUp: Bool { known != nil && defaults.string(forKey: Self.setUpKey) == known?.uuidString }
    private var isIncomplete: Bool { movesKnownPendant && known != nil && !isSetUp }

    /// Notes which pendant the system has set up. With none paired yet, that is the pendant to
    /// use: the sheet leaves out one that is set up already, so asking again would not find it.
    private func takeOver() {
        let identifiers = accessories.identifiers
        guard let pendant = known ?? identifiers.first, identifiers.contains(pendant) else { return }
        BluetoothTransport.setKnownPendant(pendant, in: defaults)
        defaults.set(pendant.uuidString, forKey: Self.setUpKey)
    }

    /// - Returns: False if the system refused the sheet or did nothing.
    private func showSheet(_ request: AccessoryRequest) async -> Bool {
        let (stream, continuation) = AsyncStream<Step>.makeStream()
        steps = continuation
        defer { steps = nil }
        accessories.showSheet(request) { continuation.yield(.refused) }
        let patience = patience
        let timer = Task {
            try? await Task.sleep(for: patience)
            continuation.yield(.silence)
        }
        defer { timer.cancel() }
        var isShown = false
        for await step in stream {
            switch step {
            case .shown:
                isShown = true
                noteOffered(request)
            case .closed:
                return true
            case .moved where !isShown:
                return true
            case .refused:
                // Not counted as offered: iOS also refuses for passing reasons, such as an alert
                // that is still on screen.
                Self.log.error("The setup sheet was refused")
                return false
            case .silence where !isShown:
                // Counted, or every start would wait this long for nothing.
                noteOffered(request)
                Self.log.error("The setup sheet did not show")
                return false
            case .moved, .silence:
                break
            }
        }
        return isShown
    }

    private func noteOffered(_ request: AccessoryRequest) {
        if case .move = request { defaults.set(true, forKey: Self.offeredKey) }
    }

    private func waitUntilActive() async -> Bool {
        let deadline = ContinuousClock.now + patience
        while isActive == nil, ContinuousClock.now < deadline {
            try? await Task.sleep(for: .milliseconds(20))
        }
        return isActive == true
    }

    private func handle(_ event: AccessoryEvent) {
        Self.log.notice("Accessory event: \(String(describing: event), privacy: .public)")
        switch event {
        case .activated: isActive = true
        case .ended:
            isActive = false
            steps?.finish()
        case .sheetShown: steps?.yield(.shown)
        case .sheetClosed: steps?.yield(.closed)
        case .moved: steps?.yield(.moved)
        case .added: break
        case .removed(let identifier):
            if identifier == known { forget() }
            return
        }
        // The system can finish moving the pendant after `run` stopped waiting for it.
        guard !isRunning, let known, accessories.identifiers.contains(known) else { return }
        takeOver()
        refresh()
    }

    private func forget() {
        BluetoothTransport.setKnownPendant(nil, in: defaults)
        defaults.removeObject(forKey: Self.setUpKey)
        problem = nil
        pendantRemoved()
    }
}

extension PendantSession {
    /// Sets the pendant up, then connects to it. The link has to end first: iOS refuses the
    /// sheet while the app holds Bluetooth.
    public func connect(settingUp setup: PendantSetup) async {
        guard await !setup.isRunning else { return }
        await disconnect()
        if await setup.run() { connect() }
    }
}
