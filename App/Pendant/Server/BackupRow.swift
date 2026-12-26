import ServerKit
import SwiftUI

/// Where the backup of everything on this iPhone stands. Shows nothing when no server is set up.
struct BackupLines: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        if let status = model.backup?.status(of: model.recordings) {
            StatusLine(status.label, systemImage: status.symbolName)
            switch status {
            case .backedUp(let time):
                // Turns "Today" into "Yesterday" while the app stays open.
                TimelineView(.everyMinute) { _ in
                    Text(Self.dayAndTime.string(from: time)).font(.footnote).foregroundStyle(.secondary)
                }
            case .backingUp(let done, let total, let progress):
                ProgressView(value: progress) {
                    if total > 0 {
                        Text("\(done) of ^[\(total) recording](inflect: true)").font(.footnote).foregroundStyle(.secondary).monospacedDigit()
                    }
                }
            case .waiting(let recordings, let problem):
                Text(Self.reason(for: problem, waiting: recordings, isSyncing: isSyncing)).font(.footnote)
            case .serverNotReachable(let recordings):
                Text("\(Self.onlyHere(recordings)) Check that your server is on. The app keeps trying.").font(.footnote)
            }
        }
    }

    private var isSyncing: Bool { if case .running = model.pendant.sync { true } else { false } }

    /// "Today at 9:05 AM"
    private static let dayAndTime: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .long
        formatter.timeStyle = .short
        formatter.doesRelativeDateFormatting = true
        return formatter
    }()

    /// - Parameter recordings: none when only what the pendant saved between recordings is left.
    private static func onlyHere(_ recordings: Int) -> String {
        switch recordings {
        case 0: "The latest from your pendant is only on this iPhone."
        case 1: "1 recording is only on this iPhone."
        default: "\(recordings) recordings are only on this iPhone."
        }
    }

    private static func reason(for problem: BackupProblem?, waiting recordings: Int, isSyncing: Bool) -> String {
        let backsUp = recordings > 1 ? "They back up" : "It backs up"
        return switch problem {
        case nil: "\(onlyHere(recordings)) \(backsUp) \(isSyncing ? "after the sync" : "as soon as your server answers")."
        case .offline: "\(onlyHere(recordings)) \(backsUp) when this iPhone is online."
        case .server(.deviceRefused): "\(onlyHere(recordings)) \(ServerError.deviceRefused.localizedDescription)"
        case .server(.unexpectedAnswer(status: 500...)), .server(.refused(status: 500..., _, _)):
            "\(onlyHere(recordings)) Your server had a problem. Check it on the computer that runs it. The app keeps trying."
        case .server(let error): "\(onlyHere(recordings)) \(error.localizedDescription) The app keeps trying."
        case .refusedPages:
            """
            Your server couldn't confirm part of \(recordings == 0 ? "what your pendant saved" : recordings == 1 ? "1 recording" : "\(recordings) recordings"). \
            Everything else is backed up. The app tries again each time you open it.
            """
        case .storage: "This iPhone couldn't read its saved recordings to back them up. The app keeps trying."
        }
    }
}

/// A status and its icon, starting where the line above starts.
struct StatusLine: View {
    let text: String
    let systemImage: String

    init(_ text: String, systemImage: String) {
        self.text = text
        self.systemImage = systemImage
    }

    var body: some View {
        // A Label in a list gets a wide icon.
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: systemImage).accessibilityHidden(true)
            Text(text)
        }
        .font(.subheadline)
    }
}

/// Appears under the server when trying now could help sooner than the app's own next try.
struct TryBackupAgain: View {
    @Environment(AppModel.self) private var model
    @State private var isTryingAgain = false

    var body: some View {
        if model.backup?.status(of: model.recordings)?.canTryAgain == true {
            Button("Try again") {
                isTryingAgain = true
                Task {
                    await model.backup?.start().value
                    isTryingAgain = false
                }
            }
            .fontWeight(.semibold)
            .disabled(isTryingAgain)
        }
    }
}

extension View {
    /// Says each change of the backup's status once, whichever screen is open.
    func announcesBackup() -> some View { modifier(BackupAnnouncer()) }
}

private struct BackupAnnouncer: ViewModifier {
    @Environment(AppModel.self) private var model
    @Environment(SampleMode.self) private var samples

    func body(content: Content) -> some View {
        content.onChange(of: model.backup?.status(of: model.recordings)?.label) { old, label in
            // Among the samples it would sound as if they were backed up.
            if old != nil, let label, samples.shown == nil { AccessibilityNotification.Announcement(label).post() }
        }
    }
}

/// The state of one recording that isn't backed up, under its time.
struct BackupLabel: View {
    let state: RecordingBackup

    var body: some View {
        // A Label in a list gets a wide icon and moves the line between the rows.
        HStack(spacing: 6) {
            Image(systemName: state == .backingUp ? "arrow.up" : "clock").accessibilityHidden(true)
            // Without this a list cuts it off at the largest text sizes.
            Text(state == .backingUp ? "Backing up" : "Waiting to back up").fixedSize(horizontal: false, vertical: true)
        }
        .font(.subheadline)
        .foregroundStyle(.secondary)
    }
}

/// The words and icons DESIGN.md fixes, letter for letter.
private extension BackupStatus {
    var label: String {
        switch self {
        case .backedUp: "Backed up"
        case .backingUp: "Backing up"
        case .waiting: "Waiting to back up"
        case .serverNotReachable: "Server not reachable"
        }
    }

    var symbolName: String {
        switch self {
        case .backedUp: "checkmark"
        case .backingUp: "arrow.up"
        case .waiting: "clock"
        case .serverNotReachable: "exclamationmark.triangle"
        }
    }

    /// Whether pressing a button could help sooner than the app's own next try.
    var canTryAgain: Bool {
        switch self {
        case .serverNotReachable: true
        case .waiting(_, .server(let error)): error != .deviceRefused
        case .waiting(_, .refusedPages), .waiting(_, .storage): true
        case .waiting, .backedUp, .backingUp: false
        }
    }
}
