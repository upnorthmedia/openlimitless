import Foundation
import PendantKit

/// What the app says about audio the pendant keeps leaving out of its syncs.
extension HeldUpAudio {
    var title: String {
        guard isLasting else { return "Some audio hasn't arrived" }
        return switch shape {
        case .passedOver: "The pendant isn't sending some audio"
        case .stoppedThere: "The pendant stops sending at one point"
        }
    }

    var detail: String {
        guard isLasting else { return "\(amount), \(misses). The app keeps trying. \(everythingElse)" }
        return switch shape {
        case .passedOver: "\(amount), \(misses) since \(firstDay). \(everythingElse) The pendant can't make room past it."
        // It can have passed over this part before, and sent all that was recorded by then.
        case .stoppedThere where isEverythingElseSaved:
            "\(amount), \(misses) since \(firstDay). \(everythingElse) Audio recorded from now on can't be copied."
        case .stoppedThere: "\(amount), \(misses) since \(firstDay). Audio recorded after it can't be copied."
        }
    }

    /// For Sync history, after what else that sync did.
    var note: String { "\(amount) is held up, \(misses). \(everythingElse)" }

    private var amount: String {
        "About \(duration.formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide, maximumUnitCount: 1)))"
    }

    private var misses: String {
        let count = "missed in \(syncs == 1 ? "1 sync" : "\(syncs) syncs")"
        // The count is the oldest page's. Others can have been missed less often.
        return pages == 1 ? count : "the first part \(count)"
    }

    private var everythingElse: String {
        if isEverythingElseSaved { return "Everything else is saved on this iPhone." }
        return switch shape {
        case .passedOver: "Some other audio hasn't arrived either."
        case .stoppedThere: "Audio recorded after it hasn't arrived either."
        }
    }

    private var firstDay: String {
        let calendar = Calendar.current
        let yesterday = calendar.date(byAdding: .day, value: -1, to: AppModel.now())
        return yesterday.map { calendar.isDate(firstMissedAt, inSameDayAs: $0) } == true
            ? "yesterday" : firstMissedAt.formatted(.dateTime.month(.wide).day())
    }
}
