import Foundation

/// The envelope around every Bluetooth write and notification.
package struct PendantPacket: Equatable, Sendable {
    package let messageIndex: UInt64
    package let sequence: Int
    package let count: Int
    package let payload: Data

    package init(messageIndex: UInt64, sequence: Int, count: Int, payload: Data) {
        self.messageIndex = messageIndex
        self.sequence = sequence
        self.count = count
        self.payload = payload
    }

    package init(_ data: Data) throws {
        let message = try ProtobufMessage(data)
        messageIndex = message.varint(1) ?? 0
        sequence = message.int(2) ?? 0
        count = message.int(3) ?? 0
        payload = message.bytes(4) ?? Data()
    }

    package func encoded() -> Data {
        var writer = ProtobufWriter()
        writer.varint(1, messageIndex)
        writer.varint(2, UInt64(sequence))
        writer.varint(3, UInt64(count))
        writer.bytes(4, payload)
        return writer.data
    }
}

/// Rebuilds messages that span several notifications. A message is returned only when
/// all of its fragments arrived, so a lost notification never leaves a hole in audio.
struct PacketAssembler {
    private struct Pending {
        let count: Int
        var fragments: [Int: Data] = [:]
    }

    /// Unfinished messages this far behind the newest one will never complete.
    private static let window: UInt64 = 64
    private static let maximumFragments = 1024
    private var pending: [UInt64: Pending] = [:]
    /// Messages dropped because they could not be rebuilt.
    private(set) var dropped = 0
    /// How many messages still lack a fragment.
    var unfinished: Int { pending.count }

    mutating func add(_ packet: PendantPacket) -> Data? {
        guard (1...Self.maximumFragments).contains(packet.count), (0..<packet.count).contains(packet.sequence) else {
            dropped += 1
            return nil
        }
        if packet.count == 1 {
            if pending.removeValue(forKey: packet.messageIndex) != nil { dropped += 1 }
            return packet.payload
        }
        if pending.count > Int(Self.window) {
            let before = pending.count
            pending = pending.filter { index, _ in
                max(index, packet.messageIndex) - min(index, packet.messageIndex) <= Self.window
            }
            dropped += before - pending.count
        }
        var message = pending[packet.messageIndex] ?? Pending(count: packet.count)
        // Numbers can be used again, so what doesn't fit belongs to another message.
        if message.count != packet.count || message.fragments[packet.sequence, default: packet.payload] != packet.payload {
            message = Pending(count: packet.count)
            dropped += 1
        }
        message.fragments[packet.sequence] = packet.payload
        guard message.fragments.count == packet.count else {
            pending[packet.messageIndex] = message
            return nil
        }
        pending[packet.messageIndex] = nil
        return (0..<packet.count).reduce(into: Data()) { $0.append(message.fragments[$1]!) }
    }

    mutating func reset() {
        pending.removeAll()
    }
}
