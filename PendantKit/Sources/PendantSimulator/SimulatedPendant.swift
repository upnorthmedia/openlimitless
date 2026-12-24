import Foundation
import PendantKit

/// Stands in for a real pendant where there is no Bluetooth, such as the iOS simulator.
/// It speaks the same bytes, so everything above the Bluetooth layer runs unchanged.
///
/// Like a real pendant, it is still writing its newest page: a download starts with a
/// partial copy of that page, then sends the finished pages in order and goes quiet.
public final class SimulatedPendant: PendantTransport, @unchecked Sendable {
    public struct Page: Sendable {
        public let index: Int
        public let body: Data

        public init(index: Int, body: Data) {
            self.index = index
            self.body = body
        }
    }

    public struct Faults: Sendable {
        /// Loses one notification of each of these pages.
        public var damagedPages: Set<Int> = []
        /// Drops the connection just before this page.
        public var disconnectBeforePage: Int?
        /// Goes quiet just before this page.
        public var stallBeforePage: Int?

        public init() {}
    }

    public let events: AsyncStream<TransportEvent>

    private let continuation: AsyncStream<TransportEvent>.Continuation
    private let queue = DispatchQueue(label: "pendant.simulated")
    private let pageInterval: TimeInterval
    // Everything below is confined to `queue`.
    private var pages: [Page]
    private var faults: Faults
    private var storageInstance: UInt64 = 7
    private var isConnected = false
    private var messageIndex: UInt64 = 0
    private var transfer = 0
    private var received: [Data] = []

    public init(pages: [Page], faults: Faults = Faults(), pageInterval: TimeInterval = 0) {
        self.pages = pages
        self.faults = faults
        self.pageInterval = pageInterval
        (events, continuation) = AsyncStream.makeStream()
    }

    /// The payload of every command received so far, without its envelope.
    public var receivedCommands: [Data] { queue.sync { received } }

    public func setFaults(_ faults: Faults) {
        queue.sync { self.faults = faults }
    }

    public func setPages(_ pages: [Page]) {
        queue.sync { self.pages = pages }
    }

    /// Replaces everything stored, as a factory reset does.
    public func wipe(leaving pages: [Page]) {
        queue.sync {
            self.pages = pages
            storageInstance += 1
        }
    }

    public func start() {
        queue.async { [self] in
            guard !isConnected else { return }
            continuation.yield(.searching)
            continuation.yield(.connecting)
            isConnected = true
            continuation.yield(.ready)
        }
    }

    public func stop() {
        queue.async { [self] in
            isConnected = false
            transfer += 1
        }
    }

    public func send(_ data: Data) {
        queue.async { [self] in
            guard isConnected, let packet = try? PendantPacket(data),
                  let command = try? ProtobufMessage(packet.payload) else { return }
            received.append(packet.payload)
            if command.bytes(14) != nil { reply { $0.message(1, self.writeInfo) } }
            if command.bytes(21) != nil { reply { $0.message(5, self.writeStatus) } }
            if let mode = try? command.message(8) {
                transfer += 1
                if mode.varint(1) == 1 {
                    if faults.stallBeforePage != pages.first?.index, pages.count > 1, let newest = pages.last {
                        // An unfinished page holds only its start time so far.
                        send(Page(index: newest.index, body: Data(newest.body.prefix(7))), sequence: 0)
                    }
                    sendPage(at: 0, transfer: transfer)
                }
            }
        }
    }

    // MARK: - On queue

    private func writeInfo(_ info: inout ProtobufWriter) {
        info.varint(1, 0x51)
        info.bytes(2, Data("SIMULATED".utf8))
        info.bytes(3, Data("1.1.20".utf8))
        info.varint(5, storageInstance)
    }

    private func writeStatus(_ status: inout ProtobufWriter) {
        let total = 95_232
        status.message(5) {
            $0.nonzero(1, UInt64(pages.first?.index ?? 0))
            // Empty storage is reported as page -1 in 32 bits.
            $0.nonzero(2, UInt64(pages.last?.index ?? 0xffff_ffff))
            $0.nonzero(4, UInt64(total - pages.count))
            $0.varint(5, UInt64(total))
        }
        status.message(7) { $0.varint(1, 1) }
        status.message(9) {
            $0.varint(3, UInt64(bitPattern: -11))
            $0.varint(5, 82)
        }
    }

    private func sendPage(at position: Int, transfer: Int) {
        guard isConnected, transfer == self.transfer, position < pages.count - 1 else { return }
        let page = pages[position]
        if faults.stallBeforePage == page.index { return }
        if faults.disconnectBeforePage == page.index {
            faults.disconnectBeforePage = nil
            isConnected = false
            continuation.yield(.disconnected)
            return
        }
        send(page, sequence: position)
        queue.asyncAfter(deadline: .now() + pageInterval) { [self] in
            sendPage(at: position + 1, transfer: transfer)
        }
    }

    private func send(_ page: Page, sequence: Int) {
        reply(losingAFragment: faults.damagedPages.contains(page.index)) {
            $0.message(2) {
                $0.varint(1, 2)
                $0.varint(2, 1)
                $0.varint(3, 1)
                $0.nonzero(4, UInt64(sequence))
                $0.nonzero(5, UInt64(page.index))
                $0.bytes(6, page.body)
            }
        }
    }

    private func reply(losingAFragment: Bool = false, _ build: (inout ProtobufWriter) -> Void) {
        var writer = ProtobufWriter()
        build(&writer)
        let fragmentSize = 480
        let count = max(1, (writer.data.count + fragmentSize - 1) / fragmentSize)
        for sequence in 0..<count where !(losingAFragment && sequence == count / 2) {
            let payload = Data(writer.data.dropFirst(sequence * fragmentSize).prefix(fragmentSize))
            continuation.yield(.received(PendantPacket(
                messageIndex: messageIndex, sequence: sequence, count: count, payload: payload
            ).encoded()))
        }
        messageIndex += 1
    }
}

private extension ProtobufWriter {
    /// Zero is never sent: that is how protobuf represents default values.
    mutating func nonzero(_ number: Int, _ value: UInt64) {
        if value != 0 { varint(number, value) }
    }
}
