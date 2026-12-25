import Foundation
import Security
import ServerKit

/// The pairing is one Keychain item: its address and names are useless without the token, and
/// kept together they can't disagree.
struct KeychainPairingStorage: PairingStorage {
    private var item: [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: "openlimitless.server",
            kSecAttrAccount: "pairing",
        ]
    }

    func load() throws -> Data? {
        var query = item
        query[kSecReturnData] = true
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &found)
        if status == errSecItemNotFound { return nil }
        try check(status)
        return found as? Data
    }

    func save(_ data: Data) throws {
        let values: [CFString: Any] = [
            kSecValueData: data,
            // Bluetooth wakes the app while the iPhone is locked, and it has to reach the server then.
            // "This device only" keeps the token out of backups and off other devices.
            kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let status = SecItemUpdate(item as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            try check(SecItemAdd(item.merging(values) { $1 } as CFDictionary, nil))
        } else {
            try check(status)
        }
    }

    func delete() throws {
        let status = SecItemDelete(item as CFDictionary)
        if status != errSecItemNotFound { try check(status) }
    }

    private func check(_ status: OSStatus) throws {
        if status != errSecSuccess { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
    }
}
