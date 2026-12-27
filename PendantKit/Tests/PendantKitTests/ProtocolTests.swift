import Foundation
import PendantSimulator
import Testing
@testable import PendantKit

func hex(_ string: String) -> Data {
    let digits = Array(string.filter { !$0.isWhitespace })
    return Data(stride(from: 0, to: digits.count, by: 2).map { UInt8(String(digits[$0...$0 + 1]), radix: 16)! })
}

func fixture(_ name: String) throws -> Data {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "hex", subdirectory: "Fixtures"))
    return hex(try String(contentsOf: url, encoding: .utf8))
}

/// A page captured from a real pendant, as it arrives inside a message.
func realPage(_ number: Int) throws -> StoredPage {
    var writer = ProtobufWriter()
    writer.bytes(2, try fixture("\(number).storagebuffer"))
    guard case .page(let page) = try PendantMessage(writer.data) else {
        throw ProtobufError.truncated
    }
    return page
}

struct CommandTests {
    // Expected bytes come from two independent clients that work with real pendants.
    @Test func setCurrentTimeMatchesWorkingClient() {
        #expect(PendantCommand.setCurrentTime(milliseconds: 1_750_000_000_000).encoded(messageIndex: 0, requestID: 1)
            == hex("080010001801 2210 3207 0880b883a1f732 f201 0408011000"))
    }

    @Test func downloadModeMatchesWorkingClient() {
        #expect(PendantCommand.setTransferMode(.download).encoded(messageIndex: 0, requestID: 1)
            == hex("0800100018 01 220d 420408011000 f20104 08011000"))
    }

    @Test func statusRequestMatchesWorkingClient() {
        let bytes = PendantCommand.getDeviceStatus.encoded(messageIndex: 0, requestID: 1)
        #expect(bytes.suffix(10) == hex("aa0100 f20104 08011000"))
    }

    // Field 7 holding the last page to free in its field 1, which is the layout the clients
    // that free storage on real pendants send. These bytes were worked out from it by hand.
    @Test func freeingNamesTheLastVerifiedPage() async throws {
        let folder = Folder()
        let store = try PageStore(url: folder.database)
        try await store.save((0..<310).map { stored(SimulatedPendant.telemetryPage($0, at: start)) }, from: source, finishedBefore: 310)
        let info = PendantInfo(deviceID: 0x51, serialNumber: nil, firmwareVersion: nil, storageInstance: 7)
        let storage = PendantStatus.Storage(oldestPage: 0, newestPage: 309, freePages: 94_922, totalPages: 95_232)
        let proof = try #require(try await store.pagesSafeToFree(on: info, holding: storage))
        #expect(PendantCommand.freeStorage(proof).encoded(messageIndex: 0, requestID: 1)
            == hex("080010001801 220c 3a0308ac02 f20104 08011000"))
    }
}

struct ResponseTests {
    @Test(arguments: ["status-recording.notification", "status-idle.notification"])
    func realReplyNamesTheRequestItAnswers(name: String) throws {
        let response = try PendantResponse(PendantPacket(fixture(name)).payload)
        #expect(response?.requestID == 2)
        #expect(response?.isRefusal == false)
    }

    @Test func readsARefusal() throws {
        var writer = ProtobufWriter()
        writer.message(6) {
            $0.varint(1, 9)
            $0.message(2) { $0.varint(1, 3) }
        }
        let response = try PendantResponse(writer.data)
        #expect(response?.requestID == 9)
        #expect(response?.isRefusal == true)
    }

    @Test func messageThePendantSentUnpromptedAnswersNothing() throws {
        var writer = ProtobufWriter()
        writer.bytes(2, try fixture("3935.storagebuffer"))
        #expect(try PendantResponse(writer.data) == nil)
    }
}

struct ProtobufTests {
    @Test func rejectsLengthPastTheEnd() {
        #expect(throws: ProtobufError.truncated) { try ProtobufMessage(hex("0a05 01")) }
    }

    @Test func rejectsHugeLength() {
        #expect(throws: ProtobufError.truncated) { try ProtobufMessage(hex("0a ffffffffffffffffff01")) }
    }

    @Test func rejectsEndlessVarint() {
        #expect(throws: ProtobufError.malformedVarint) { try ProtobufMessage(hex("08 ffffffffffffffffffffff01")) }
    }

    @Test func readsNegativeNumbers() throws {
        #expect(try ProtobufMessage(hex("18 f5ffffffffffffffff01")).int(3) == -11)
    }

    @Test func surviveArbitraryDamage() throws {
        let page = try fixture("3937.storagebuffer")
        var generator = SystemRandomNumberGenerator()
        for _ in 0..<2000 {
            var damaged = page.prefix(Int.random(in: 0...page.count, using: &generator))
            if !damaged.isEmpty { damaged[Int.random(in: 0..<damaged.count, using: &generator)] ^= .random(in: 1...255) }
            _ = try? PendantMessage(Data(damaged))
            _ = try? FlashPage(Data(damaged))
        }
    }
}

struct RealPendantDataTests {
    @Test func readsAudioPages() throws {
        let page = try realPage(3937)
        #expect(page.index == 3937)
        let decoded = try FlashPage(page.body)
        #expect(decoded.opusPackets.count == 72)
        #expect(decoded.opusPackets.allSatisfy { $0.first == 0xb8 })
        #expect(decoded.encryptedChunks == 0)
        #expect(decoded.startedAt > 1_790_000_000_000)
        #expect(try FlashPage(realPage(3936).body).opusPackets.count == 1)
    }

    @Test(arguments: [3935, 4891, 61432]) func readsPagesWithoutAudio(number: Int) throws {
        let page = try realPage(number)
        #expect(page.index == number)
        #expect(try FlashPage(page.body).opusPackets.isEmpty)
    }

    @Test func readsPageThePendantCouldNotRecover() throws {
        let page = try realPage(49052)
        #expect(page.index == 49052)
        #expect(page.body.isEmpty)
    }

    // In the idle capture all storage is free: the only page is the one still being written.
    @Test(arguments: [("status-recording.notification", true, -11, 65422...65432), ("status-idle.notification", false, 0, nil)])
    func readsStatus(name: String, isListening: Bool, milliamps: Int, pages: ClosedRange<Int>?) throws {
        guard case .status(let status) = try PendantMessage(PendantPacket(fixture(name)).payload) else {
            Issue.record("not a status")
            return
        }
        #expect(status.isListening == isListening)
        #expect(status.battery == PendantBattery(percent: 14, milliamps: milliamps))
        #expect(status.storage?.totalPages == 95_232)
        #expect(status.storage?.pages == pages)
    }
}

struct StorageReportTests {
    @Test(arguments: [(0, 0xffff_ffff, 95_232), (0, -1, 95_232), (0, 0, 95_232)])
    func emptyStorageHasNoPages(oldest: Int, newest: Int, free: Int) {
        #expect(PendantStatus.Storage(oldestPage: oldest, newestPage: newest, freePages: free, totalPages: 95_232).pages == nil)
    }

    @Test func pageZeroArrivesWithoutANumber() throws {
        var writer = ProtobufWriter()
        writer.message(2) { $0.bytes(6, Data([1])) }
        #expect(try PendantMessage(writer.data) == .page(StoredPage(session: 0, run: 0, index: 0, body: Data([1]))))
    }
}

struct PacketAssemblerTests {
    private func packet(_ index: UInt64, _ sequence: Int, _ count: Int, _ byte: UInt8) -> PendantPacket {
        PendantPacket(messageIndex: index, sequence: sequence, count: count, payload: Data([byte]))
    }

    @Test func joinsFragmentsInOrder() {
        var assembler = PacketAssembler()
        #expect(assembler.add(packet(1, 2, 3, 3)) == nil)
        #expect(assembler.add(packet(1, 0, 3, 1)) == nil)
        #expect(assembler.add(packet(2, 0, 1, 9)) == Data([9]))
        #expect(assembler.add(packet(1, 1, 3, 2)) == Data([1, 2, 3]))
    }

    @Test func neverMixesMessagesThatReuseAnIndex() {
        var assembler = PacketAssembler()
        #expect(assembler.add(packet(1, 0, 3, 1)) == nil)
        #expect(assembler.add(packet(1, 1, 2, 5)) == nil)
        #expect(assembler.add(packet(1, 0, 2, 4)) == Data([4, 5]))
    }

    /// "No message in the download lacked a fragment", from the plan for a page the pendant never
    /// delivers, also when the next message has the same number and as many fragments.
    @Test func countsAMessageThatAnotherWithItsIndexCutOff() {
        var assembler = PacketAssembler()
        #expect(assembler.add(packet(1, 0, 3, 1)) == nil)
        #expect(assembler.add(packet(1, 1, 3, 2)) == nil)
        #expect(assembler.add(packet(1, 0, 3, 4)) == nil)
        #expect(assembler.dropped == 1)
        #expect(assembler.add(packet(1, 2, 3, 6)) == nil)
        #expect(assembler.add(packet(1, 1, 3, 5)) == Data([4, 5, 6]))
        #expect(assembler.dropped == 1)
        #expect(assembler.unfinished == 0)
    }

    @Test func ignoresImpossibleFragments() {
        var assembler = PacketAssembler()
        #expect(assembler.add(packet(1, 0, 0, 1)) == nil)
        #expect(assembler.add(packet(1, 3, 3, 1)) == nil)
        #expect(assembler.add(packet(1, -1, 3, 1)) == nil)
    }
}
