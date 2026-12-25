import Foundation

/// Where a server lives, such as `https://recorder.example.ts.net`.
public struct ServerAddress: Hashable, Sendable {
    public enum Problem: Error, Equatable {
        case notAnAddress
        case notSecure
    }

    /// Never ends in a slash.
    public let url: URL

    #if DEBUG
    public static let allowsLocalHTTP = true
    #else
    public static let allowsLocalHTTP = false
    #endif

    /// Takes what a person types: `https` is assumed when no scheme is given.
    /// - Parameter allowsLocalHTTP: whether plain `http` to this computer itself is accepted.
    public init(_ text: String, allowsLocalHTTP: Bool = Self.allowsLocalHTTP) throws(Problem) {
        var text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.contains("://") { text = "https://" + text }
        guard
            let typed = URLComponents(string: text, encodingInvalidCharacters: false),
            let host = typed.encodedHost?.lowercased(), !host.isEmpty,
            typed.user == nil, typed.password == nil
        else { throw .notAnAddress }

        switch typed.scheme?.lowercased() {
        case "https": break
        case "http":
            guard allowsLocalHTTP, ["localhost", "127.0.0.1", "[::1]"].contains(host) else { throw .notSecure }
        default: throw .notAnAddress
        }

        var address = URLComponents()
        address.scheme = typed.scheme?.lowercased()
        address.encodedHost = host
        address.port = typed.port
        address.percentEncodedPath = typed.percentEncodedPath
        while address.percentEncodedPath.hasSuffix("/") { address.percentEncodedPath.removeLast() }
        guard let url = address.url else { throw .notAnAddress }
        self.url = url
    }

    /// The address as a person reads it. `https` goes without saying.
    public var displayName: String {
        let text = url.absoluteString
        return text.hasPrefix("https://") ? String(text.dropFirst("https://".count)) : text
    }
}

extension ServerAddress: Codable {
    public init(from decoder: any Decoder) throws {
        try self.init(decoder.singleValueContainer().decode(String.self))
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(url.absoluteString)
    }
}

extension ServerAddress.Problem: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .notAnAddress: "That isn't a server address. It looks like https://recorder.example.com."
        case .notSecure: "The server's address has to start with https."
        }
    }
}

/// An address with a pairing code, from the server's QR code or from the button on the page it opens.
///
/// - The QR code holds `https://<address>/pair?code=<code>`.
/// - The page's button opens `openlimitless://pair?server=<address>&code=<code>`, with the whole
///   address percent-encoded. A universal link can't do this: it needs a domain the app was built with.
public struct PairingLink: Hashable, Sendable {
    public struct NotAPairingLink: LocalizedError, Equatable {
        public init() {}
        public var errorDescription: String? { "That isn't a pairing code from an OpenLimitless server." }
    }

    public let address: ServerAddress
    public let code: String

    public init(address: ServerAddress, code: String) {
        self.address = address
        self.code = code.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// - Throws: `NotAPairingLink`, or the address's own `ServerAddress.Problem`.
    public init(_ text: String, allowsLocalHTTP: Bool = ServerAddress.allowsLocalHTTP) throws {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var link = URLComponents(string: text, encodingInvalidCharacters: false) else { throw NotAPairingLink() }
        func value(_ name: String) -> String? {
            link.queryItems?.first { $0.name == name }?.value.flatMap { $0.isEmpty ? nil : $0 }
        }
        guard let code = value("code") else { throw NotAPairingLink() }

        switch link.scheme?.lowercased() {
        case "openlimitless":
            guard link.host == "pair", let server = value("server") else { throw NotAPairingLink() }
            self.init(address: try ServerAddress(server, allowsLocalHTTP: allowsLocalHTTP), code: code)
        case "https", "http":
            guard link.path.hasSuffix("/pair") else { throw NotAPairingLink() }
            link.path.removeLast("/pair".count)
            link.query = nil
            link.fragment = nil
            self.init(address: try ServerAddress(link.string ?? "", allowsLocalHTTP: allowsLocalHTTP), code: code)
        default:
            throw NotAPairingLink()
        }
    }
}
