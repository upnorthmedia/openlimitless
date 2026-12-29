import PendantKit
import SwiftUI

/// When each recording of today was made and how long it ran, as blocks on the day's hours. A press brings the
/// nearest one's row into view.
struct DayStrip: View {
    let recordings: [Recording]
    let find: (Recording) -> Void

    @ScaledMetric(relativeTo: .caption2) private var hourHeight: CGFloat = 14

    private struct Block {
        let recording: Recording
        let start: Date
        /// When its last sound was recorded, so with the pauses that the pendant skipped.
        let end: Date
        /// In hours since midnight, and no further than the next one.
        let hours: ClosedRange<Double>
    }

    var body: some View {
        let blocks = blocks
        if !blocks.isEmpty {
            let hours = Self.hours(for: blocks)
            VStack(alignment: .leading, spacing: 5) {
                GeometryReader { geometry in
                    let place = { (hour: Double) -> CGFloat in (hour - hours[0]) / (hours[hours.count - 1] - hours[0]) * geometry.size.width }
                    ZStack(alignment: .leading) {
                        BandTrack()
                        ForEach(hours.dropFirst().dropLast(), id: \.self) { hour in
                            Rectangle().fill(.primary.opacity(0.3)).frame(width: 1).offset(x: place(hour))
                        }
                        ForEach(blocks, id: \.recording.id) { block in
                            RoundedRectangle(cornerRadius: 3.5)
                                .fill(Color(.amber))
                                // One of a few seconds would be too thin to see.
                                .frame(width: max(4, place(block.hours.upperBound) - place(block.hours.lowerBound)), height: 18)
                                .offset(x: place(block.hours.lowerBound))
                        }
                    }
                    .clipShape(.rect(cornerRadius: 7))
                    // The strip is lower than a finger, so what is above and below it counts too.
                    .contentShape(.rect.inset(by: -9))
                    .onTapGesture { finger in
                        let nearest = blocks.min { Self.distance(finger.x, to: $0, place) < Self.distance(finger.x, to: $1, place) }
                        if let nearest { find(nearest.recording) }
                    }
                }
                .frame(height: 26)
                HoursRow(hours: hours).frame(height: hourHeight)
            }
            // A drawing, so it stops where the words around it go on growing.
            .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
            .accessibilityElement()
            .accessibilityLabel(Self.spoken(blocks))
        }
    }

    private var blocks: [Block] {
        recordings.compactMap { recording in
            guard let start = recording.startedAt, recording.duration > 0 else { return nil }
            let end = max(start, recording.date(at: Int(recording.duration * 1000)) ?? start.addingTimeInterval(recording.duration))
            let from = Self.hour(of: start)
            let to = Calendar.current.isDate(end, inSameDayAs: start) ? Self.hour(of: end) : 24
            return Block(recording: recording, start: start, end: end, hours: from...max(from, to))
        }
    }

    private static func hour(of date: Date) -> Double {
        let time = Calendar.current.dateComponents([.hour, .minute, .second], from: date)
        return Double(time.hour ?? 0) + Double(time.minute ?? 0) / 60 + Double(time.second ?? 0) / 3600
    }

    /// Those with a name. The strip starts and ends on one, and covers the whole day once something lies outside the
    /// usual hours.
    private static func hours(for blocks: [Block]) -> [Double] {
        blocks.allSatisfy { $0.hours.lowerBound >= 6 && $0.hours.upperBound <= 22 } ? [6, 10, 14, 18, 22] : [0, 6, 12, 18, 24]
    }

    private static func distance(_ x: CGFloat, to block: Block, _ place: (Double) -> CGFloat) -> CGFloat {
        max(place(block.hours.lowerBound) - x, x - place(block.hours.upperBound), 0)
    }

    private static func spoken(_ blocks: [Block]) -> String {
        let times = [blocks.map(\.start).min(), blocks.map(\.end).max()].compactMap { $0?.formatted(date: .omitted, time: .shortened) }
        return "\(blocks.count) recording\(blocks.count == 1 ? "" : "s"), between \(times[0]) and \(times[1])"
    }
}

/// The hours' names, each under its own line.
private struct HoursRow: View {
    let hours: [Double]

    var body: some View {
        GeometryReader { geometry in
            let room: CGFloat = 64
            ForEach(hours.indices, id: \.self) { index in
                let isLast = index == hours.count - 1
                let x = (hours[index] - hours[0]) / (hours[hours.count - 1] - hours[0]) * geometry.size.width
                Text(Self.name(of: hours[index]))
                    .font(.hour)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .frame(width: room, alignment: index == 0 ? .leading : isLast ? .trailing : .center)
                    .offset(x: index == 0 ? 0 : isLast ? x - room : x - room / 2)
            }
        }
    }

    /// "10 AM", or "10" where people count to 24.
    private static func name(of hour: Double) -> String {
        Date(timeIntervalSince1970: hour * 3600).formatted(Date.FormatStyle(timeZone: .gmt).hour()).inOneFont
    }
}
