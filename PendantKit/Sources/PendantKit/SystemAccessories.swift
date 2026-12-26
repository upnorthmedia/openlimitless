#if os(iOS)
import AccessorySetupKit
import CoreBluetooth
import UIKit

/// AccessorySetupKit's list and sheet. The simulator has neither.
///
/// The app crashes if a descriptor asks for anything `App/Info.plist` does not list.
@MainActor
public final class SystemAccessories: AccessoryList {
    private let session = ASAccessorySession()
    private let name: String
    private let picture: UIImage

    /// - Parameters:
    ///   - name: What the sheet calls the pendant.
    ///   - picture: What the sheet shows, in a space of 180 by 120 points.
    public init(name: String, picture: UIImage) {
        self.name = name
        self.picture = picture
    }

    public var identifiers: Set<UUID> {
        Set(session.accessories.filter { $0.state == .authorized }.compactMap(\.bluetoothIdentifier))
    }

    public func activate(_ handler: @escaping @MainActor (AccessoryEvent) -> Void) {
        session.activate(on: .main) { event in
            guard let event = AccessoryEvent(event) else { return }
            MainActor.assumeIsolated { handler(event) }
        }
    }

    public func showSheet(_ request: AccessoryRequest, refused: @escaping @MainActor () -> Void) {
        let items: [ASPickerDisplayItem]
        switch request {
        case .add:
            // Some of these pendants are never found by their service, so the sheet also looks for
            // the name and company they advertise: https://github.com/BasedHardware/omi/issues/27313
            let named = ASDiscoveryDescriptor()
            named.bluetoothCompanyIdentifier = ASBluetoothCompanyIdentifier(rawValue: 0xFFFF)
            named.bluetoothNameSubstring = "Pendant"
            items = [Self.byService, named].map {
                ASPickerDisplayItem(name: name, productImage: picture, descriptor: $0)
            }
        case .move(let identifier):
            // Alone, because next to an item to look for, iOS moves nothing until a new pendant is found.
            let item = ASMigrationDisplayItem(name: name, productImage: picture, descriptor: Self.byService)
            item.peripheralIdentifier = identifier
            items = [item]
        }
        session.showPicker(for: items) { error in
            guard error != nil else { return }
            Task { @MainActor in refused() }
        }
    }

    private static var byService: ASDiscoveryDescriptor {
        let descriptor = ASDiscoveryDescriptor()
        descriptor.bluetoothServiceUUID = BluetoothTransport.serviceUUID
        return descriptor
    }
}

private extension AccessoryEvent {
    init?(_ event: ASAccessoryEvent) {
        let identifier = event.accessory?.bluetoothIdentifier
        switch event.eventType {
        case .activated: self = .activated
        case .invalidated: self = .ended
        case .pickerDidPresent: self = .sheetShown
        case .pickerDidDismiss: self = .sheetClosed
        case .migrationComplete: self = .moved
        case .accessoryAdded:
            guard let identifier else { return nil }
            self = .added(identifier)
        case .accessoryRemoved:
            guard let identifier else { return nil }
            self = .removed(identifier)
        default: return nil
        }
    }
}
#endif
