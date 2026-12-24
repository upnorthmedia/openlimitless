import Foundation

public enum ProtobufError: Error, Equatable {
    case truncated
    case malformedVarint
    case unsupportedWireType(Int)
}

/// Walks the fields of one protobuf message. Every length is bounds-checked, so a
/// damaged packet throws instead of being read as something it is not.
package struct ProtobufMessage {
    package enum Value: Equatable {
        case varint(UInt64)
        case bytes(Data)
        case fixed(Data)
    }

    package let fields: [(number: Int, value: Value)]

    package init(_ data: Data) throws {
        var fields: [(number: Int, value: Value)] = []
        var cursor = data.startIndex

        func readVarint() throws -> UInt64 {
            var result: UInt64 = 0
            for shift in stride(from: UInt64(0), to: 70, by: 7) {
                guard cursor < data.endIndex else { throw ProtobufError.truncated }
                let byte = data[cursor]
                cursor += 1
                result |= UInt64(byte & 0x7f) << shift
                if byte < 0x80 { return result }
            }
            throw ProtobufError.malformedVarint
        }

        func readBytes(_ count: UInt64) throws -> Data {
            guard count <= UInt64(data.endIndex - cursor) else { throw ProtobufError.truncated }
            let end = cursor + Int(count)
            defer { cursor = end }
            return Data(data[cursor..<end])
        }

        while cursor < data.endIndex {
            let key = try readVarint()
            guard let number = Int(exactly: key >> 3) else { throw ProtobufError.malformedVarint }
            switch key & 7 {
            case 0: fields.append((number, .varint(try readVarint())))
            case 1: fields.append((number, .fixed(try readBytes(8))))
            case 2: fields.append((number, .bytes(try readBytes(try readVarint()))))
            case 5: fields.append((number, .fixed(try readBytes(4))))
            default: throw ProtobufError.unsupportedWireType(Int(key & 7))
            }
        }
        self.fields = fields
    }

    package func varint(_ number: Int) -> UInt64? {
        for case (number, .varint(let value)) in fields { return value }
        return nil
    }

    /// Protobuf int32/int64 values, including sign-extended negatives.
    package func int(_ number: Int) -> Int? {
        varint(number).map { Int(Int64(bitPattern: $0)) }
    }

    package func bytes(_ number: Int) -> Data? {
        for case (number, .bytes(let value)) in fields { return value }
        return nil
    }

    package func allBytes(_ number: Int) -> [Data] {
        fields.compactMap { field in
            guard field.number == number, case .bytes(let value) = field.value else { return nil }
            return value
        }
    }

    package func string(_ number: Int) -> String? {
        bytes(number).flatMap { String(data: $0, encoding: .utf8) }
    }

    package func message(_ number: Int) throws -> ProtobufMessage? {
        try bytes(number).map(ProtobufMessage.init)
    }
}

package struct ProtobufWriter {
    package private(set) var data = Data()

    package init() {}

    package mutating func varint(_ number: Int, _ value: UInt64) {
        appendVarint(UInt64(number) << 3)
        appendVarint(value)
    }

    package mutating func bytes(_ number: Int, _ value: Data) {
        appendVarint(UInt64(number) << 3 | 2)
        appendVarint(UInt64(value.count))
        data.append(value)
    }

    package mutating func message(_ number: Int, _ build: (inout ProtobufWriter) -> Void) {
        var writer = ProtobufWriter()
        build(&writer)
        bytes(number, writer.data)
    }

    private mutating func appendVarint(_ value: UInt64) {
        var remaining = value
        while remaining > 0x7f {
            data.append(UInt8(remaining & 0x7f) | 0x80)
            remaining >>= 7
        }
        data.append(UInt8(remaining))
    }
}
