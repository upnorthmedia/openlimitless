import Foundation

public struct PendantInfo: Equatable, Sendable {
    public let deviceID: UInt64
    public let serialNumber: String?
    public let firmwareVersion: String?
    /// Changes when the pendant's storage is wiped, after which page numbers restart.
    public let storageInstance: UInt64
}

public struct PendantBattery: Equatable, Sendable {
    public let percent: Int
    /// Negative while discharging.
    public let milliamps: Int

    public var isCharging: Bool { milliamps > 0 }
}

public struct PendantStatus: Equatable, Sendable {
    public struct Storage: Equatable, Sendable {
        public let oldestPage: Int
        public let newestPage: Int
        public let freePages: Int
        public let totalPages: Int

        /// Pages waiting on the pendant, or nil when it holds none.
        /// The newest one is still being written.
        public var pages: ClosedRange<Int>? {
            guard freePages < totalPages, newestPage >= oldestPage else { return nil }
            return oldestPage...newestPage
        }

        public var usedFraction: Double {
            totalPages > 0 ? Double(totalPages - freePages) / Double(totalPages) : 0
        }
    }

    public let storage: Storage?
    public let battery: PendantBattery?
    /// False after the button is held to switch recording off. Nil when not reported.
    public let isListening: Bool?
}

public struct StoredPage: Equatable, Sendable {
    public let session: Int
    public let run: Int
    public let index: Int
    /// The pendant's own bytes. Empty when the pendant could not read the page back.
    public let body: Data
}

public enum PendantMessage: Equatable, Sendable {
    case info(PendantInfo)
    case status(PendantStatus)
    case battery(PendantBattery)
    case page(StoredPage)
    case other

    /// Decodes a reassembled message.
    init(_ payload: Data) throws {
        let message = try ProtobufMessage(payload)
        if let info = try message.message(1) {
            self = .info(PendantInfo(
                deviceID: info.varint(1) ?? 0,
                serialNumber: info.string(2),
                firmwareVersion: info.string(3),
                storageInstance: info.varint(5) ?? 0
            ))
        } else if let page = try message.message(2) {
            // Zero is never sent, so a missing number is page 0.
            self = .page(StoredPage(
                session: page.int(2) ?? 0,
                run: page.int(3) ?? 0,
                index: page.int(5) ?? 0,
                body: page.bytes(6) ?? Data()
            ))
        } else if let status = try message.message(5) {
            self = .status(try PendantStatus(status))
        } else if let battery = try message.message(7).flatMap(PendantBattery.init) {
            self = .battery(battery)
        } else {
            self = .other
        }
    }
}

/// Names the request a message answers. Updates the pendant sends on its own have none,
/// which is how a fresh answer is told apart from an older report.
struct PendantResponse: Equatable, Sendable {
    let requestID: UInt64
    /// True when the pendant reported an error instead of doing what was asked.
    let isRefusal: Bool

    init?(_ payload: Data) throws {
        guard let response = try ProtobufMessage(payload).message(6), let requestID = response.varint(1) else { return nil }
        self.requestID = requestID
        let error = try response.message(2)
        isRefusal = (error?.varint(1) ?? 0) != 0 || error?.bytes(2) != nil
    }
}

extension PendantBattery {
    init?(_ message: ProtobufMessage) {
        guard let percent = message.int(5) else { return nil }
        self.init(percent: percent, milliamps: message.int(3) ?? 0)
    }
}

extension PendantStatus {
    init(_ message: ProtobufMessage) throws {
        storage = try message.message(5).flatMap { storage in
            // Page 0 is omitted on the wire, so only the total proves this is a real report.
            guard let total = storage.int(5) else { return nil }
            return Storage(
                oldestPage: storage.int(1) ?? 0,
                newestPage: storage.int(2) ?? 0,
                freePages: storage.int(4) ?? 0,
                totalPages: total
            )
        }
        battery = try message.message(9).flatMap(PendantBattery.init)
        isListening = try message.message(7).map { ($0.int(1) ?? 0) != 0 }
    }
}
