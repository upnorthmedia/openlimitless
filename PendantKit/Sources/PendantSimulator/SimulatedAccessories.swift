import Foundation
import PendantKit

/// Stands in for AccessorySetupKit, which has no sheet in the iOS simulator and is missing on
/// macOS. It answers each request the way iOS has been seen to.
@MainActor public final class SimulatedAccessories: AccessoryList {
    public enum Answer: Sendable {
        /// Shows the sheet, sets the pendant up and closes it.
        case setsUp
        /// Sets the pendant up without showing anything, as iOS 26.4 can.
        case setsUpUnseen
        /// Shows the sheet, which the person closes.
        case closed
        /// Reports an error, as while the app still holds Bluetooth.
        case refused
        /// Does nothing and reports nothing.
        case silent
    }

    /// The pendant the sheet finds when it looks for a new one.
    public static let pendant = UUID(uuidString: "7E9F1C52-0D3B-4B7C-9E55-2C6B1D0A4F18")!

    public private(set) var identifiers: Set<UUID>
    /// Every request for the sheet, in order.
    public private(set) var requests: [AccessoryRequest] = []
    private var answers: [Answer]
    private let activates: Bool
    private var handler: (@MainActor (AccessoryEvent) -> Void)?

    /// - Parameters:
    ///   - answers: One for each request. The last one goes on answering.
    ///   - activates: False leaves the session without an answer.
    public init(_ answers: Answer..., identifiers: Set<UUID> = [], activates: Bool = true) {
        self.answers = answers
        self.identifiers = identifiers
        self.activates = activates
    }

    public func activate(_ handler: @escaping @MainActor (AccessoryEvent) -> Void) {
        self.handler = handler
        if activates { Task { handler(.activated) } }
    }

    public func showSheet(_ request: AccessoryRequest, refused: @escaping @MainActor () -> Void) {
        requests.append(request)
        let answer = answers.count > 1 ? answers.removeFirst() : answers[0]
        Task {
            switch answer {
            case .setsUp:
                handler?(.sheetShown)
                setUp(request)
                handler?(.sheetClosed)
            case .setsUpUnseen: setUp(request)
            case .closed:
                handler?(.sheetShown)
                handler?(.sheetClosed)
            case .refused: refused()
            case .silent: break
            }
        }
    }

    /// Sets the pendant up long after it was asked to.
    public func finishLate(_ request: AccessoryRequest) { setUp(request) }

    /// The person has the system forget the pendant.
    /// - Parameter isNoticed: False while the app is not running to hear of it.
    public func remove(_ identifier: UUID, isNoticed: Bool = true) {
        identifiers.remove(identifier)
        if isNoticed { handler?(.removed(identifier)) }
    }

    private func setUp(_ request: AccessoryRequest) {
        switch request {
        case .add:
            identifiers.insert(Self.pendant)
            handler?(.added(Self.pendant))
        case .move(let identifier):
            identifiers.insert(identifier)
            handler?(.moved)
        }
    }
}

extension PendantSetup {
    /// For the simulator: a pendant paired before accessory setup existed, whose sheet iOS
    /// refuses the first time. Starts afresh each time the app does.
    public static func demoRefusedOnce() -> PendantSetup {
        let suite = "PendantSetup.demo"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        BluetoothTransport.setKnownPendant(SimulatedAccessories.pendant, in: defaults)
        return PendantSetup(
            accessories: SimulatedAccessories(.refused, .setsUp), movesKnownPendant: true, defaults: defaults
        )
    }
}
