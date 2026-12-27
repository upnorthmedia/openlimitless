import CoreBluetooth
import Foundation

/// The part of `CBCentralManager` the transport uses, so that a test can say what iOS says.
protocol BluetoothCentral: AnyObject {
    var state: CBManagerState { get }
    func retrieveConnectedPeripherals(withServices serviceUUIDs: [CBUUID]) -> [CBPeripheral]
    func retrievePeripherals(withIdentifiers identifiers: [UUID]) -> [CBPeripheral]
    func scanForPeripherals(withServices serviceUUIDs: [CBUUID]?, options: [String: Any]?)
    func stopScan()
    func connect(_ peripheral: CBPeripheral, options: [String: Any]?)
    func cancelPeripheralConnection(_ peripheral: CBPeripheral)
}

extension CBCentralManager: BluetoothCentral {}

/// Bluetooth link to a real pendant.
///
/// All mutable state is confined to `queue`, which is also where CoreBluetooth calls back.
public final class BluetoothTransport: NSObject, PendantTransport, @unchecked Sendable {
    typealias MakeCentral = @Sendable (any CBCentralManagerDelegate, DispatchQueue, [String: Any]) -> any BluetoothCentral

    public let events: AsyncStream<TransportEvent>

    static var serviceUUID: CBUUID { CBUUID(string: "632DE001-604C-446B-A80F-7963E950F3FB") }
    private let commandsUUID = CBUUID(string: "632DE002-604C-446B-A80F-7963E950F3FB")
    private let repliesUUID = CBUUID(string: "632DE003-604C-446B-A80F-7963E950F3FB")
    private static let knownPendantKey = "knownPendantIdentifier"
    /// Pairing starts with the first write, which fails until the person accepts the prompt.
    /// Few enough that cancelling the prompt does not keep bringing it back.
    private static let maximumPairingAttempts = 4
    private static let pairingRetryDelay: TimeInterval = 3
    /// A link shorter than this counts as a fault, and faults slow down reconnecting.
    private static let healthyLinkDuration: TimeInterval = 10
    /// A backgrounded app runs for about ten seconds after each Bluetooth event. A reconnect
    /// delayed past that is never asked for, and with no connect request waiting iOS has
    /// nothing to wake the app for, or to start it again for once it has ended it.
    private static let maximumReconnectDelay: TimeInterval = 5
    /// How long iOS has to keep saying that Bluetooth is off before the person is told. Every new
    /// manager hears "off" first, and a false "off" is over once a second manager was asked.
    private static let offGrace: TimeInterval = 2
    /// The first wait before asking a new manager. Each one after it is twice as long.
    private static let renewalDelay: TimeInterval = 0.5
    private static let maximumRenewalDelay: TimeInterval = 30
    /// iOS takes a pendant for lost after 20 seconds and looks about every 10, so a link that
    /// lasts this long is one iOS leaves alone.
    private static let undisturbedLinkDuration: TimeInterval = 60
    /// A new manager has said "on" within 31 ms of its first "off". Later than this, someone
    /// turned Bluetooth on.
    private static let renewedAnswerDelay: TimeInterval = 0.3
    /// One false "off" can pass by itself.
    private static let interruptionsWorthSaying = 2

    private let queue = DispatchQueue(label: "pendant.bluetooth")
    private let continuation: AsyncStream<TransportEvent>.Continuation
    private let restoreIdentifier: String?
    private let defaults: UserDefaults
    private let makeCentral: MakeCentral

    private var central: (any BluetoothCentral)?
    private var peripheral: CBPeripheral?
    private var commandCharacteristic: CBCharacteristic?
    private var replyCharacteristic: CBCharacteristic?
    private var isStarted = false
    private var outbox: [Data] = []
    private var isWriting = false
    private var isPaired = false
    private var pairingAttempts = 0
    private var connectedAt: Date?
    private var consecutiveFaults = 0
    /// Counts up each time iOS says "off", so that a wait begun for an earlier time does nothing.
    /// Nil while Bluetooth is on.
    private var offEpisode: Int?
    private var offEpisodes = 0
    /// How many managers were made since iOS said "off".
    private var renewals = 0
    private var renewedAt: Date?
    /// How often a new manager was told "on" while the one before it still heard "off".
    private var interruptions = 0

    /// - Parameter restoreIdentifier: Lets iOS hand a live connection back after it
    ///   relaunches the app. Requires the Bluetooth background mode.
    public convenience init(restoreIdentifier: String? = nil, defaults: UserDefaults = .standard) {
        self.init(restoreIdentifier: restoreIdentifier, defaults: defaults) {
            CBCentralManager(delegate: $0, queue: $1, options: $2)
        }
    }

    init(restoreIdentifier: String? = nil, defaults: UserDefaults, makeCentral: @escaping MakeCentral) {
        self.restoreIdentifier = restoreIdentifier
        self.defaults = defaults
        self.makeCentral = makeCentral
        (events, continuation) = AsyncStream.makeStream()
    }

    /// True once this app has connected to a pendant before.
    public static func hasKnownPendant(defaults: UserDefaults = .standard) -> Bool {
        knownPendant(in: defaults) != nil
    }

    static func knownPendant(in defaults: UserDefaults) -> UUID? {
        defaults.string(forKey: knownPendantKey).flatMap(UUID.init)
    }

    package static func setKnownPendant(_ identifier: UUID?, in defaults: UserDefaults) {
        defaults.set(identifier?.uuidString, forKey: knownPendantKey)
    }

    public func start() {
        queue.async { [self] in
            isStarted = true
            pairingAttempts = 0
            consecutiveFaults = 0
            renewals = 0
            guard let central else {
                // Creating the manager is what shows the Bluetooth permission prompt.
                openCentral()
                return
            }
            stateChanged(of: central)
        }
    }

    /// Lets go of the central manager too, before returning: iOS refuses the sheet that sets up a
    /// pendant for as long as the app has one.
    public func stop() {
        queue.sync {
            isStarted = false
            if central?.state == .poweredOn { central?.stopScan() }
            dropPeripheral()
            central = nil
            offEpisode = nil
        }
    }

    public func send(_ data: Data) {
        queue.async { [self] in
            guard isPaired else { return }
            outbox.append(data)
            writeNext()
        }
    }

    // MARK: - On queue

    private func openCentral(asksForBluetooth: Bool = true) {
        var options: [String: Any] = [:]
        options[CBCentralManagerOptionRestoreIdentifierKey] = restoreIdentifier
        if !asksForBluetooth { options[CBCentralManagerOptionShowPowerAlertKey] = false }
        central = makeCentral(self, queue, options)
    }

    /// iOS can tell this app alone that Bluetooth is off, and never take it back. After Apple's
    /// setup sheet turned Bluetooth on itself, iOS 27 was seen to leave the sheet's search running.
    /// That search can't find a pendant that is connected, so iOS counted it as lost, ended the
    /// link and told the app "off". A new manager is told the truth.
    private func bluetoothWentOff() {
        peripheral = nil
        resetLink()
        if offEpisode == nil {
            offEpisodes += 1
            offEpisode = offEpisodes
            renewals = 0
            continuation.yield(.disconnected)
            let episode = offEpisodes
            queue.asyncAfter(deadline: .now() + Self.offGrace) { [weak self] in
                guard let self, isStarted, offEpisode == episode else { return }
                continuation.yield(.problem(.bluetoothOff))
            }
        }
        let episode = offEpisode
        let renewal = renewals
        let delay = min(Self.maximumRenewalDelay, Self.renewalDelay * pow(2, Double(renewal)))
        queue.asyncAfter(deadline: .now() + delay) { [weak self] in
            guard let self, isStarted, offEpisode == episode, renewals == renewal else { return }
            renewals += 1
            renewedAt = .now
            // The old one goes first: two with the same restore identifier are not allowed.
            central = nil
            openCentral(asksForBluetooth: false)
        }
    }

    private func bluetoothIsOn() {
        if offEpisode != nil, let renewedAt, -renewedAt.timeIntervalSinceNow < Self.renewedAnswerDelay {
            interruptions += 1
            if interruptions == Self.interruptionsWorthSaying { continuation.yield(.interrupted(true)) }
        }
        offEpisode = nil
        findPendant()
    }

    private func noteUndisturbedLink() {
        guard interruptions > 0 else { return }
        let since = connectedAt
        queue.asyncAfter(deadline: .now() + Self.undisturbedLinkDuration) { [weak self] in
            guard let self, let since, connectedAt == since else { return }
            interruptions = 0
            continuation.yield(.interrupted(false))
        }
    }

    private func findPendant() {
        guard isStarted, let central, central.state == .poweredOn else { return }
        if let peripheral, peripheral.state == .connected {
            didConnect(peripheral)
            return
        }
        // Another app on this phone may already hold the connection.
        if let connected = central.retrieveConnectedPeripherals(withServices: [Self.serviceUUID]).first {
            connect(connected)
            return
        }
        continuation.yield(.searching)
        if let identifier = Self.knownPendant(in: defaults),
           let known = central.retrievePeripherals(withIdentifiers: [identifier]).first {
            // Never times out, and completes in the background when the pendant is back in range.
            peripheral = known
            known.delegate = self
            central.connect(known, options: nil)
        }
        // Also look for it afresh: a pendant that was reset can come back under a new identifier.
        central.scanForPeripherals(withServices: [Self.serviceUUID], options: nil)
    }

    private func connect(_ found: CBPeripheral) {
        guard let central else { return }
        if let peripheral, peripheral.identifier != found.identifier {
            // A scan result can arrive after the scan was stopped. It must not end a link that is up.
            guard peripheral.state != .connected else { return }
            dropPeripheral()
        }
        peripheral = found
        found.delegate = self
        central.stopScan()
        continuation.yield(.connecting)
        central.connect(found, options: nil)
    }

    private func didConnect(_ connected: CBPeripheral) {
        central?.stopScan()
        resetLink()
        connectedAt = .now
        noteUndisturbedLink()
        continuation.yield(.connecting)
        connected.discoverServices([Self.serviceUUID])
    }

    /// Ends the connection to a peripheral the app has finished with, or withdraws the request
    /// for one: the person stopped, pairing failed in a way only they can fix, or a scan found
    /// the pendant under another identifier. Every other fault goes to `startOver`.
    ///
    /// Letting go of the object without this call changes nothing for a waiting request, which
    /// CoreBluetooth cancels with the object. A link kept after giving up would hold the
    /// pendant away from the phone it is paired to, with nothing on screen to let it go.
    private func dropPeripheral() {
        if let peripheral, central?.state == .poweredOn { central?.cancelPeripheralConnection(peripheral) }
        peripheral = nil
        resetLink()
    }

    private func resetLink() {
        commandCharacteristic = nil
        replyCharacteristic = nil
        outbox = []
        isWriting = false
        isPaired = false
        connectedAt = nil
    }

    private func fail(_ problem: LinkProblem) {
        isStarted = false
        if central?.state == .poweredOn { central?.stopScan() }
        dropPeripheral()
        continuation.yield(.problem(problem))
    }

    /// Reconnects unless the failure is one only the person can fix.
    private func linkEnded(_ ended: CBPeripheral, error: Error?) {
        guard ended === peripheral else { return }
        let wasHealthy = isPaired && (connectedAt.map { -$0.timeIntervalSinceNow } ?? 0) >= Self.healthyLinkDuration
        resetLink()
        guard isStarted else { return }
        if Self.isPairingForgotten(error) {
            fail(.pairingForgotten)
            return
        }
        if pairingAttempts >= Self.maximumPairingAttempts {
            fail(.pairingRefused)
            return
        }
        continuation.yield(.disconnected)
        if wasHealthy {
            // Queue the reconnect now: iOS may suspend the app before a delay could end.
            consecutiveFaults = 0
            findPendant()
        } else {
            consecutiveFaults += 1
            let delay = min(Self.maximumReconnectDelay, pow(2, Double(consecutiveFaults - 1)))
            queue.asyncAfter(deadline: .now() + delay) { [weak self] in
                guard let self, connectedAt == nil else { return }
                findPendant()
            }
        }
    }

    /// iOS can report this directly or wrapped inside another error.
    private static func isPairingForgotten(_ error: Error?) -> Bool {
        var next = error as NSError?
        while let current = next {
            if current.domain == CBErrorDomain, current.code == CBError.peerRemovedPairingInformation.rawValue { return true }
            next = current.userInfo[NSUnderlyingErrorKey] as? NSError
        }
        return false
    }

    /// Sets a link that is up but unusable going again, on the same link. Ending it would
    /// leave no link and no connect request until the reconnect is asked for, and in that
    /// gap iOS has nothing to wake the app for. A link that has dropped is left to `linkEnded`.
    private func startOver(_ peripheral: CBPeripheral) {
        let identifier = peripheral.identifier
        let since = connectedAt
        queue.asyncAfter(deadline: .now() + Self.pairingRetryDelay) { [weak self] in
            guard let self, isStarted, let current = self.peripheral, current.identifier == identifier,
                  current.state == .connected, connectedAt == since else { return }
            // A session that was told the link is ready has to hear that it starts again.
            if isPaired { continuation.yield(.disconnected) }
            didConnect(current)
        }
    }

    private func subscribe() {
        guard let peripheral, let replyCharacteristic else { return }
        peripheral.setNotifyValue(true, for: replyCharacteristic)
        // A link iOS hands back after starting the app again can still be subscribed,
        // and then nothing may come back to say so.
        if replyCharacteristic.isNotifying { sendPairingProbe() }
    }

    /// The first write makes iOS pair. Commands wait until it succeeds.
    private func sendPairingProbe() {
        guard !isPaired, outbox.isEmpty else { return }
        outbox = [PendantCommand.pairingProbe]
        writeNext()
    }

    private func writeNext() {
        guard !isWriting, let next = outbox.first, let peripheral, let commandCharacteristic else { return }
        isWriting = true
        peripheral.writeValue(next, for: commandCharacteristic, type: .withResponse)
    }
}

extension BluetoothTransport: CBCentralManagerDelegate {
    public func centralManager(_ central: CBCentralManager, willRestoreState state: [String: Any]) {
        let restored = state[CBCentralManagerRestoredStatePeripheralsKey] as? [CBPeripheral]
        peripheral = restored?.first
        peripheral?.delegate = self
        if peripheral != nil { continuation.yield(.restored) }
    }

    public func centralManagerDidUpdateState(_ central: CBCentralManager) {
        stateChanged(of: central)
    }

    /// On queue.
    func stateChanged(of central: any BluetoothCentral) {
        guard isStarted, central === self.central else { return }
        switch central.state {
        case .poweredOn: bluetoothIsOn()
        case .poweredOff: bluetoothWentOff()
        case .unauthorized: lostBluetooth(.bluetoothNotAllowed)
        case .unsupported: lostBluetooth(.bluetoothUnsupported)
        case .resetting:
            // The system Bluetooth service restarted; every peripheral object is now invalid.
            peripheral = nil
            resetLink()
            continuation.yield(.disconnected)
        default: break
        }
    }

    /// Stays started, so turning Bluetooth back on reconnects without another tap.
    private func lostBluetooth(_ problem: LinkProblem) {
        offEpisode = nil
        peripheral = nil
        resetLink()
        continuation.yield(.problem(problem))
    }

    public func centralManager(
        _ central: CBCentralManager, didDiscover found: CBPeripheral,
        advertisementData: [String: Any], rssi: NSNumber
    ) {
        guard isStarted else { return }
        connect(found)
    }

    public func centralManager(_ central: CBCentralManager, didConnect connected: CBPeripheral) {
        guard isStarted, connected === peripheral else { return }
        didConnect(connected)
    }

    public func centralManager(_ central: CBCentralManager, didFailToConnect failed: CBPeripheral, error: Error?) {
        linkEnded(failed, error: error)
    }

    public func centralManager(
        _ central: CBCentralManager, didDisconnectPeripheral ended: CBPeripheral, error: Error?
    ) {
        linkEnded(ended, error: error)
    }
}

extension BluetoothTransport: CBPeripheralDelegate {
    public func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard peripheral === self.peripheral else { return }
        guard let service = peripheral.services?.first(where: { $0.uuid == Self.serviceUUID }) else {
            startOver(peripheral)
            return
        }
        peripheral.discoverCharacteristics([commandsUUID, repliesUUID], for: service)
    }

    public func peripheral(
        _ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?
    ) {
        guard peripheral === self.peripheral else { return }
        guard let commands = service.characteristics?.first(where: { $0.uuid == commandsUUID }),
              let replies = service.characteristics?.first(where: { $0.uuid == repliesUUID }) else {
            startOver(peripheral)
            return
        }
        commandCharacteristic = commands
        replyCharacteristic = replies
        subscribe()
    }

    public func peripheral(
        _ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic, error: Error?
    ) {
        guard peripheral === self.peripheral, characteristic.uuid == repliesUUID else { return }
        guard characteristic.isNotifying else {
            retryWhilePairing(peripheral, error: error) { [weak self] in self?.subscribe() }
            return
        }
        sendPairingProbe()
    }

    public func peripheral(
        _ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?
    ) {
        guard peripheral === self.peripheral, characteristic.uuid == repliesUUID,
              let value = characteristic.value else { return }
        continuation.yield(.received(value))
    }

    public func peripheral(
        _ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?
    ) {
        guard peripheral === self.peripheral, characteristic.uuid == commandsUUID else { return }
        isWriting = false
        if error != nil {
            retryWhilePairing(peripheral, error: error) { [weak self] in self?.writeNext() }
            return
        }
        if !outbox.isEmpty { outbox.removeFirst() }
        if !isPaired {
            isPaired = true
            pairingAttempts = 0
            Self.setKnownPendant(peripheral.identifier, in: defaults)
            continuation.yield(.ready)
        }
        writeNext()
    }

    /// iOS reports these errors while its own pairing prompt is still on screen.
    private func retryWhilePairing(
        _ peripheral: CBPeripheral, error: Error?, _ retry: @escaping @Sendable () -> Void
    ) {
        if Self.isPairingForgotten(error) {
            fail(.pairingForgotten)
            return
        }
        let code = (error as? CBATTError)?.code
        guard code == .insufficientEncryption || code == .insufficientAuthentication else {
            startOver(peripheral)
            return
        }
        pairingAttempts += 1
        guard pairingAttempts < Self.maximumPairingAttempts else {
            fail(.pairingRefused)
            return
        }
        let identifier = peripheral.identifier
        queue.asyncAfter(deadline: .now() + Self.pairingRetryDelay) { [weak self] in
            guard let current = self?.peripheral, current.identifier == identifier, current.state == .connected else { return }
            retry()
        }
    }
}
