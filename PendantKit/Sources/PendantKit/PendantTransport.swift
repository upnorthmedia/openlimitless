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
    /// Connected and listening for replies. Commands can be sent.
    case ready
    case received(Data)
    case disconnected
    case problem(LinkProblem)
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
