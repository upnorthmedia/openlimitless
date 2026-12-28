import Foundation
import PendantKit

/// Stands in for a real pendant where there is no Bluetooth, such as the iOS simulator.
/// It speaks the same bytes, so everything above the Bluetooth layer runs unchanged.
///
/// Like a real pendant, it is still writing its newest page: a download starts with a
/// partial copy of that page, then sends the finished pages in order, oldest first, and
/// goes quiet. Freeing storage removes pages for good, and `deletions` records each one.
public final class SimulatedPendant: PendantTransport, @unchecked Sendable {
    public struct Page: Sendable {
        public let index: Int
        public let body: Data

        public init(index: Int, body: Data) {
            self.index = index
            self.body = body
        }
    }

    /// A page the pendant no longer holds because it was asked to free it.
    public struct Deletion: Sendable {
        public let storageInstance: UInt64
        public let page: Page
        /// True if the pendant had not finished writing the page.
        public let wasBeingWritten: Bool
    }

    public enum FreeingFault: Sendable {
        /// Accepts the request and frees nothing.
        case ignored
        /// Answers with an error and frees nothing.
        case refused
        /// Frees one page more than it was asked to.
        case excessive
        /// Frees the pages, then drops the connection once.
        case disconnects
    }

    public enum Reply: Sendable, CaseIterable {
        case info, status, freeing
    }

    public enum Moment: Sendable {
        /// Asked to free storage, before it answers.
        case freeing
        /// Told that the download is over.
        case afterDownload
    }

    public struct Faults: Sendable {
        /// Loses one notification of each of these pages.
        public var damagedPages: Set<Int> = []
        /// Drops the connection just before this page.
        public var disconnectBeforePage: Int?
        /// Goes quiet just before this page.
        public var stallBeforePage: Int?
        /// Leaves these pages out of every download and goes on with the next.
        public var withheldPages: Set<Int> = []
        /// Ends every download at this page and still answers what it is asked. Unlike a stall at
        /// its oldest page, it has sent the start of its newest page by then.
        public var stopsAtPage: Int?
        /// Sends the page it stops at after all, once.
        public var sendsStoppedPage: Moment?
        public var freeing: FreeingFault?
        /// Replies that leave out which request they answer.
        public var unnamedReplies: Set<Reply> = []
        /// Requests it hears and never answers.
        public var unansweredRequests: Set<Reply> = []
        /// Replies that say the request failed, and still carry what was asked for.
        public var refusedReplies: Set<Reply> = []
        /// Says who it is only after it has said what it holds, though the app asks first.
        public var answersInfoLast = false
        /// The same, from when it is told to free storage.
        public var answersInfoLastOnceFreed = false
        /// Numbers its messages from the start again in every download.
        public var numbersMessagesAgain = false
        /// Starts writing a new page just before sending each of these, and says so unasked.
        public var newPageBeforePages: Set<Int> = []
        /// Someone has held its button to turn recording off.
        public var isRecordingOff = false
        /// Why there is never a link.
        public var linkProblem: LinkProblem?
        /// iOS keeps ending the link.
        public var isInterrupted = false

        public init() {}
    }

    public static let deviceID: UInt64 = 0x51

    public let events: AsyncStream<TransportEvent>

    private let continuation: AsyncStream<TransportEvent>.Continuation
    private let queue = DispatchQueue(label: "pendant.simulated")
    private let pageInterval: TimeInterval
    private let totalPages: Int
    // Everything below is confined to `queue`.
    private var pages: [Page]
    private var faults: Faults
    private var instance: UInt64
    private var isConnected = false
    private var restoresLink: Bool
    /// The request it has yet to say who it is for.
    private var infoRequest: UInt64?
    /// The last question about who it is and about what it holds.
    private var asked: [Reply: UInt64] = [:]
    private var messageIndex: UInt64 = 0
    private var transfer = 0
    private var received: [Data] = []
    private var deleted: [Deletion] = []

    /// - Parameters:
    ///   - restoresLink: The first `start()` hands back a link the system kept while the app
    ///     was not running, the way iOS does after it starts the app again.
    ///   - totalPages: How many pages it says it has room for.
    public init(
        pages: [Page], faults: Faults = Faults(), pageInterval: TimeInterval = 0, storageInstance: UInt64 = 7,
        restoresLink: Bool = false, totalPages: Int = 95_232
    ) {
        self.pages = pages
        self.faults = faults
        instance = storageInstance
        self.pageInterval = pageInterval
        self.restoresLink = restoresLink
        self.totalPages = totalPages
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

    /// Records more pages after the ones stored. The last one becomes the page being written.
    public func append(_ pages: [Page]) {
        queue.sync { self.pages += pages }
    }

    public var storageInstance: UInt64 { queue.sync { instance } }

    /// What is stored now, oldest first.
    public var storedPages: [Page] { queue.sync { pages } }

    /// Every page freed so far, in order.
    public var deletions: [Deletion] { queue.sync { deleted } }

    /// Replaces everything stored, as a factory reset does.
    public func wipe(leaving pages: [Page]) {
        queue.sync {
            self.pages = pages
            instance += 1
        }
    }

    /// Says how it is doing without being asked, as a pendant does now and then.
    /// - Parameter withStorage: False leaves out what it holds, as some updates do.
    public func reportStatus(withStorage: Bool = true) {
        queue.sync {
            guard isConnected else { return }
            reply { $0.message(5) { self.writeStatus(&$0, withStorage: withStorage) } }
        }
    }

    /// Answers its last question of this kind once more, with what is so now.
    public func answerAgain(_ kind: Reply) {
        queue.sync {
            guard isConnected, let request = asked[kind] else { return }
            reply(kind, to: request) {
                if kind == .info { $0.message(1, self.writeInfo) } else { $0.message(5) { self.writeStatus(&$0) } }
            }
        }
    }

    /// Loses the connection, as when the pendant goes out of range. It is back in range
    /// at the next `start()`.
    public func dropLink() {
        queue.sync {
            guard isConnected else { return }
            isConnected = false
            transfer += 1
            continuation.yield(.disconnected)
        }
    }

    /// Sends the page it stops at after all, at a moment when nobody asked for it.
    public func sendStoppedPage() {
        queue.sync {
            if let page = pages.first(where: { $0.index == faults.stopsAtPage }) { send(page, sequence: 0) }
        }
    }

    /// The app sets the link up again without losing it, as after a write that failed.
    public func startOver() {
        queue.sync {
            guard isConnected else { return }
            for event in [TransportEvent.startingOver, .connecting, .ready] { continuation.yield(event) }
        }
    }

    /// Goes on recording: every `interval` it finishes the page it is writing, starts the
    /// next and, while connected, reports its status without being asked.
    public func keepRecording(every interval: TimeInterval) {
        queue.asyncAfter(deadline: .now() + interval) { [weak self] in
            guard let self else { return }
            startNewPage()
            keepRecording(every: interval)
        }
    }

    public func start() {
        queue.async { [self] in
            guard !isConnected else { return }
            if let problem = faults.linkProblem {
                continuation.yield(.problem(problem))
                return
            }
            if faults.isInterrupted { continuation.yield(.interrupted(true)) }
            if restoresLink {
                restoresLink = false
                continuation.yield(.restored)
            } else {
                continuation.yield(.searching)
            }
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
            let request = (try? command.message(30))?.varint(1)
            if command.bytes(14) != nil {
                asked[.info] = request
                if faults.answersInfoLast { infoRequest = request } else { reply(.info, to: request) { $0.message(1, self.writeInfo) } }
            }
            if command.bytes(21) != nil {
                asked[.status] = request
                reply(.status, to: request) { $0.message(5) { self.writeStatus(&$0) } }
                if let infoRequest { reply(.info, to: infoRequest) { $0.message(1, self.writeInfo) } }
                infoRequest = nil
            }
            if let freeing = try? command.message(7) {
                sendStoppedPage(at: .freeing)
                free(through: freeing.int(1) ?? 0, request: request)
            }
            if let mode = try? command.message(8) {
                transfer += 1
                if mode.varint(1) == 1 {
                    if faults.numbersMessagesAgain { messageIndex = 0 }
                    if faults.stallBeforePage != pages.first?.index, pages.count > 1, let newest = pages.last,
                       !faults.withheldPages.contains(newest.index) {
                        // An unfinished page holds only its start time so far.
                        send(Page(index: newest.index, body: Data(newest.body.prefix(7))), sequence: 0)
                    }
                    sendPage(after: nil, sequence: 0, transfer: transfer)
                } else {
                    sendStoppedPage(at: .afterDownload)
                }
            }
        }
    }

    // MARK: - On queue

    /// Finishes the page being written by starting the next, and says so if anyone hears.
    private func startNewPage() {
        if let newest = pages.last { pages.append(Self.telemetryPage(newest.index + 1, at: .now)) }
        if isConnected { reply { $0.message(5) { self.writeStatus(&$0) } } }
    }

    private func writeInfo(_ info: inout ProtobufWriter) {
        info.varint(1, Self.deviceID)
        info.bytes(2, Data("SIMULATED".utf8))
        info.bytes(3, Data("1.1.20".utf8))
        info.varint(5, instance)
    }

    private func writeStatus(_ status: inout ProtobufWriter, withStorage: Bool = true) {
        if withStorage {
            status.message(5) {
                $0.nonzero(1, UInt64(pages.first?.index ?? 0))
                // Empty storage is reported as page -1 in 32 bits.
                $0.nonzero(2, UInt64(pages.last?.index ?? 0xffff_ffff))
                $0.nonzero(4, UInt64(max(0, totalPages - pages.count)))
                $0.varint(5, UInt64(totalPages))
            }
        }
        status.message(7) { $0.varint(1, faults.isRecordingOff ? 0 : 1) }
        status.message(9) {
            $0.varint(3, UInt64(bitPattern: -11))
            $0.varint(5, 82)
        }
    }

    /// Frees every page up to and including `index`, whatever state it is in. A real
    /// pendant has no way to check that the phone saved them.
    private func free(through index: Int, request: UInt64?) {
        if faults.answersInfoLastOnceFreed { faults.answersInfoLast = true }
        guard faults.freeing != .refused else {
            return reply(.freeing, to: request, error: "refused") { _ in }
        }
        if faults.freeing != .ignored {
            let last = faults.freeing == .excessive ? index + 1 : index
            let newest = pages.last?.index
            deleted += pages.filter { $0.index <= last }.map {
                Deletion(storageInstance: instance, page: $0, wasBeingWritten: $0.index == newest)
            }
            pages.removeAll { $0.index <= last }
        }
        reply(.freeing, to: request) { _ in }
        if faults.freeing == .disconnects {
            faults.freeing = nil
            isConnected = false
            continuation.yield(.disconnected)
        }
    }

    /// Sends the oldest finished page after `previous`. Going by page number keeps the
    /// download in step when pages are freed while it runs.
    private func sendPage(after previous: Int?, sequence: Int, transfer: Int) {
        guard isConnected, transfer == self.transfer,
              let page = pages.dropLast().first(where: {
                  $0.index > previous ?? .min && !faults.withheldPages.contains($0.index)
              }) else { return }
        if faults.stallBeforePage == page.index || faults.stopsAtPage == page.index { return }
        if faults.newPageBeforePages.remove(page.index) != nil { startNewPage() }
        if faults.disconnectBeforePage == page.index {
            faults.disconnectBeforePage = nil
            isConnected = false
            continuation.yield(.disconnected)
            return
        }
        send(page, sequence: sequence)
        queue.asyncAfter(deadline: .now() + pageInterval) { [self] in
            sendPage(after: page.index, sequence: sequence + 1, transfer: transfer)
        }
    }

    private func sendStoppedPage(at moment: Moment) {
        guard faults.sendsStoppedPage == moment, let page = pages.first(where: { $0.index == faults.stopsAtPage }) else { return }
        faults.sendsStoppedPage = nil
        send(page, sequence: 0)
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

    /// - Parameter request: The request this answers. A real pendant names it in every reply.
    private func reply(
        _ kind: Reply? = nil, to request: UInt64? = nil, error: String? = nil, losingAFragment: Bool = false,
        _ build: (inout ProtobufWriter) -> Void
    ) {
        if let kind, faults.unansweredRequests.contains(kind) { return }
        let error = error ?? (kind.map(faults.refusedReplies.contains) == true ? "failed" : nil)
        var writer = ProtobufWriter()
        build(&writer)
        if let request, let kind, !faults.unnamedReplies.contains(kind) {
            writer.message(6) { response in
                response.varint(1, request)
                if let error {
                    response.message(2) {
                        $0.varint(1, 1)
                        $0.bytes(2, Data(error.utf8))
                    }
                }
            }
        }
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
