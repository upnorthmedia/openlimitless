import Foundation

public enum LinkProblem: Equatable, Sendable {
    case bluetoothOff
    case bluetoothNotAllowed
    case bluetoothUnsupported
    /// The pendant refused to pair, usually because it is still paired to another device.
    case pairingRefused
    /// The pendant forgot this phone. Only the person can remove the stale pairing.
    case pairingForgotten
}

public enum TransportEvent: Equatable, Sendable {
    case searching
    case connecting
    /// The system started the app again and is handing back the pendant it kept connected,
    /// or kept waiting for, meanwhile. `ready` follows once commands can be sent.
    case restored
    /// Connected and paired. Commands can be sent.
    case ready
    case received(Data)
    /// The link is up and has to be set up again, which is not another connection. `ready` follows.
    case startingOver
    case disconnected
    case problem(LinkProblem)
    /// Whether iOS keeps telling this app that Bluetooth is off while it is on, which ends the
    /// link each time. The transport goes on connecting. Only restarting the iPhone stops it.
    case interrupted(Bool)
}

/// The link to a pendant: Bluetooth on a phone, or a simulated pendant.
public protocol PendantTransport: Sendable {
    /// Delivers events in order to a single consumer.
    var events: AsyncStream<TransportEvent> { get }
    /// Finds the pendant and keeps reconnecting until `stop()`.
    func start()
    func stop()
    func send(_ data: Data)
}
