import Foundation

/// Everything this app can ask a pendant to do.
///
/// Commands that delete recordings, reset the pendant, change its firmware or turn on
/// audio encryption are deliberately absent, so no bug can send one.
public enum PendantCommand: Equatable, Sendable {
    public enum TransferMode: Equatable, Sendable {
        /// Record to the pendant's own storage. The normal state.
        case record
        /// Send stored pages to the phone. The pendant keeps its copy and keeps recording.
        case download
    }

    case setCurrentTime(milliseconds: UInt64)
    case setTransferMode(TransferMode)
    case getDeviceInfo
    case getDeviceStatus

    /// The Bluetooth layer sends this first. iOS pairs when it is written, so a reply
    /// proves the pendant accepts this phone.
    static let pairingRequestID: UInt64 = 1
    static let firstMessageIndexAfterReady: UInt64 = 1
    static let pairingProbe = PendantCommand.getDeviceStatus.encoded(messageIndex: 0, requestID: pairingRequestID)

    /// One complete Bluetooth write. The caller owns both counters.
    public func encoded(messageIndex: UInt64, requestID: UInt64) -> Data {
        var payload = ProtobufWriter()
        switch self {
        case .setCurrentTime(let milliseconds):
            payload.message(6) { $0.varint(1, milliseconds) }
        case .setTransferMode(let mode):
            payload.message(8) {
                $0.varint(1, mode == .download ? 1 : 0)
                $0.varint(2, 0)
            }
        case .getDeviceInfo:
            payload.message(14) { _ in }
        case .getDeviceStatus:
            payload.message(21) { _ in }
        }
        payload.message(30) {
            $0.varint(1, requestID)
            $0.varint(2, 0)
        }
        return PendantPacket(messageIndex: messageIndex, sequence: 0, count: 1, payload: payload.data).encoded()
    }
}
