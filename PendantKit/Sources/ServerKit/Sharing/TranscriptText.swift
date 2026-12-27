import Foundation
import PendantKit

extension Transcript {
    /// The words for someone without this app: when it was recorded, how long it is, then a line for
    /// each segment with the time the app shows beside it.
    func text(of recording: Recording, isMissingTheEnd: Bool, timeZone: TimeZone, locale: Locale) -> String {
        let time = Date.FormatStyle(date: .omitted, time: .shortened, locale: locale, timeZone: timeZone)
        let started = recording.startedAt.map {
            "\($0.written("yyyy-MM-dd", in: timeZone)) \($0.formatted(time)), \(timeZone.identifier)"
        }
        var head = [started ?? "Unknown date", "Length \(clock(seconds: Int(recording.duration.rounded())))"]
        if recording.hasEncryptedAudio { head.append("Part of this recording is encrypted and left out.") }
        let lines = segments.map {
            "[\(recording.date(at: $0.startMs)?.formatted(time) ?? clock(seconds: $0.startMs / 1000))] \($0.text.trimmingCharacters(in: .whitespacesAndNewlines))"
        }
        var parts = [head, lines.isEmpty ? ["No words were found."] : lines]
        if isMissingTheEnd { parts.append(["The rest of this recording is not transcribed yet."]) }
        return parts.map { $0.joined(separator: "\n") }.joined(separator: "\n\n") + "\n"
    }
}

private func clock(seconds: Int) -> String {
    let parts = [seconds / 60 % 60, seconds % 60].map { $0 < 10 ? "0\($0)" : "\($0)" }
    return "\(seconds / 3600):\(parts.joined(separator: ":"))"
}

extension Date {
    /// The same on every iPhone, whatever its language, calendar and 24-hour setting.
    func written(_ format: String, in timeZone: TimeZone) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = format
        return formatter.string(from: self)
    }
}
