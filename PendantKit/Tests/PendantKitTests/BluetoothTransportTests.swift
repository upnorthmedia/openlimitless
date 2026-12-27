import CoreBluetooth
import Foundation
import Testing
@testable import PendantKit

/// iOS in place of `CBCentralManager`: what it says about Bluetooth, to each manager the app makes.
///
/// The false "off" is copied from an iPhone's log. Apple's setup sheet had left a search running, so
/// iOS counted the connected pendant as lost and told the app's manager that Bluetooth was off, for
/// good. The next manager the app made was told "off" and then "on" within 31 ms.
private final class Phone: @unchecked Sendable {
    final class Central: BluetoothCentral, @unchecked Sendable {
        var state = CBManagerState.unknown
        var isScanning = false

        func retrieveConnectedPeripherals(withServices serviceUUIDs: [CBUUID]) -> [CBPeripheral] { [] }
        func retrievePeripherals(withIdentifiers identifiers: [UUID]) -> [CBPeripheral] { [] }
        func scanForPeripherals(withServices serviceUUIDs: [CBUUID]?, options: [String: Any]?) { isScanning = true }
        func stopScan() { isScanning = false }
        func connect(_ peripheral: CBPeripheral, options: [String: Any]?) {}
        func cancelPeripheralConnection(_ peripheral: CBPeripheral) {}
    }

    private let defaults = UserDefaults(suiteName: UUID().uuidString)!
    private(set) var transport: BluetoothTransport!
    // Everything below is confined to the transport's queue.
    private var queue: DispatchQueue!
    private var isBluetoothOn: Bool
    private weak var current: Central?
    private var options: [[String: Any]] = []
    private var mostAtOnce = 0

    init(isBluetoothOn: Bool) {
        self.isBluetoothOn = isBluetoothOn
        transport = BluetoothTransport(restoreIdentifier: "test", defaults: defaults) { [unowned self] _, queue, options in
            self.queue = queue
            let central = Central()
            if current != nil { mostAtOnce = 2 }
            current = central
            self.options.append(options)
            queue.async { self.tell(central, .poweredOff) }
            queue.asyncAfter(deadline: .now() + 0.03) { if self.isBluetoothOn { self.tell(central, .poweredOn) } }
            return central
        }
    }

    var managersMade: Int { queue.sync { options.count } }
    var isSearching: Bool { queue.sync { current?.isScanning == true } }
    /// iOS refuses a second manager with the same restore identifier.
    var hadTwoManagersAtOnce: Bool { queue.sync { mostAtOnce > 1 } }
    var showsPowerAlert: [Bool] {
        queue.sync { options.map { $0[CBCentralManagerOptionShowPowerAlertKey] as? Bool ?? true } }
    }

    /// Only this app's manager is told, as in the log.
    func sayFalselyOff() { queue.sync { if let current { tell(current, .poweredOff) } } }

    func setBluetooth(on: Bool) {
        queue.sync {
            isBluetoothOn = on
            if let current { tell(current, on ? .poweredOn : .poweredOff) }
        }
    }

    private func tell(_ central: Central, _ state: CBManagerState) {
        guard central === current else { return }
        central.state = state
        central.isScanning = central.isScanning && state == .poweredOn
        transport.stateChanged(of: central)
    }
}

struct BluetoothTransportTests {
    /// What the transport says from now until `duration` has passed.
    private func events(of phone: Phone, for duration: Duration, _ body: () async throws -> Void) async throws -> [TransportEvent] {
        let task = Task {
            var heard: [TransportEvent] = []
            for await event in phone.transport.events { heard.append(event) }
            return heard
        }
        try await body()
        try await Task.sleep(for: duration)
        task.cancel()
        return await task.value
    }

    @Test func looksForThePendantAgainWhenIOSFalselySaysBluetoothIsOff() async throws {
        let phone = Phone(isBluetoothOn: true)
        let heard = try await events(of: phone, for: .seconds(3)) {
            phone.transport.start()
            try await Task.sleep(for: .milliseconds(200))
            phone.sayFalselyOff()
        }
        #expect(!heard.contains(.problem(.bluetoothOff)))
        #expect(phone.isSearching)
        #expect(!phone.hadTwoManagersAtOnce)
    }

    /// The first thing a manager of an app with a set-up accessory hears is "off".
    @Test func startingWithBluetoothOnNeverSaysItIsOff() async throws {
        let phone = Phone(isBluetoothOn: true)
        let heard = try await events(of: phone, for: .seconds(1)) { phone.transport.start() }
        #expect(!heard.contains(.problem(.bluetoothOff)))
        #expect(phone.isSearching)
        #expect(phone.managersMade == 1)
    }

    @Test func saysBluetoothIsOffWhenItIsAndConnectsOnceItIsOn() async throws {
        let phone = Phone(isBluetoothOn: false)
        let heard = try await events(of: phone, for: .milliseconds(300)) {
            phone.transport.start()
            try await Task.sleep(for: .seconds(3))
            #expect(!phone.isSearching)
            phone.setBluetooth(on: true)
        }
        #expect(heard.filter { $0 == .problem(.bluetoothOff) }.count == 1)
        #expect(heard.last == .searching)
        #expect(phone.isSearching)
        // Making a manager while Bluetooth is off has iOS ask to turn it on, which once is enough for.
        #expect(phone.showsPowerAlert.first == true)
        #expect(!phone.showsPowerAlert.dropFirst().contains(true))
    }

    @Test func saysThatIOSKeepsInterruptingOnceItHappensAgain() async throws {
        let phone = Phone(isBluetoothOn: true)
        let heard = try await events(of: phone, for: .seconds(1)) {
            phone.transport.start()
            try await Task.sleep(for: .milliseconds(200))
            phone.sayFalselyOff()
            try await Task.sleep(for: .seconds(1))
            #expect(phone.isSearching)
            phone.sayFalselyOff()
        }
        #expect(heard.filter { $0 == .interrupted(true) }.count == 1)
        #expect(heard.last == .searching)
    }

    /// Restarting the iPhone would change nothing about that.
    @Test func turningBluetoothOffAndOnIsNoInterruption() async throws {
        let phone = Phone(isBluetoothOn: true)
        let heard = try await events(of: phone, for: .milliseconds(300)) {
            phone.transport.start()
            for _ in 1...3 {
                try await Task.sleep(for: .milliseconds(200))
                phone.setBluetooth(on: false)
                // A new manager was made 0.5 seconds after "off", and the next one comes after 1.5.
                try await Task.sleep(for: .milliseconds(1100))
                phone.setBluetooth(on: true)
            }
        }
        #expect(!heard.contains(.interrupted(true)))
        #expect(phone.isSearching)
    }

    @Test func asksNothingMoreOnceThePersonStops() async throws {
        let phone = Phone(isBluetoothOn: false)
        _ = try await events(of: phone, for: .seconds(1)) {
            phone.transport.start()
            try await Task.sleep(for: .milliseconds(100))
            phone.transport.stop()
        }
        #expect(phone.managersMade == 1)
    }
}
