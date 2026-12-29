import ExtrasKit
import ServerKit
import SwiftUI
import WidgetSupport

/// Where the backup of everything on this iPhone stands. Shows nothing when no server is set up.
struct BackupRow: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        if let status = model.backup?.status(of: model.recordings) {
            VStack(alignment: .leading, spacing: 4) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: status.label.symbolName).accessibilityHidden(true)
                        Text(status.label.text)
                    }
                    .font(.rowTitle)
                    details(of: status)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("Backup")
                TryBackupAgain().padding(.top, 8)
            }
            .rowHeight()
        }
    }

    @ViewBuilder private func details(of status: BackupStatus) -> some View {
        switch status {
        case .backedUp(let time):
            DayAndTime(time)
        case .backingUp(let done, let total, let progress):
            ProgressView(value: progress) {
                if total > 0 {
                    Text("\(done) of ^[\(total) recording](inflect: true)").font(.small).foregroundStyle(.secondary).monospacedDigit()
                }
            }
        case .waiting(let recordings, let problem):
            Text(Self.reason(for: problem, waiting: recordings, isSyncing: isSyncing)).font(.detail)
        case .serverNotReachable(let recordings):
            Text("\(Self.onlyHere(recordings)) Check that your server is on. The app keeps trying.").font(.detail)
        }
    }

    private var isSyncing: Bool { if case .running = model.pendant.sync { true } else { false } }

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
            // Without this a list cuts it off at the largest text sizes.
            Text(text).fixedSize(horizontal: false, vertical: true)
        }
        .font(.detail)
    }
}

/// Appears when trying now could help sooner than the app's own next try.
private struct TryBackupAgain: View {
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
            .outlinedButton()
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
    @Environment(Extras.self) private var extras

    func body(content: Content) -> some View {
        content.onChange(of: model.backup?.status(of: model.recordings)?.label) { old, label in
            // Among the samples it would sound as if they were backed up.
            if old != nil, let label, samples.shown == nil { extras.lock.announce(label.text) }
        }
    }
}

/// The state of one recording that isn't backed up, on its row.
struct BackupLabel: View {
    let state: RecordingBackup

    var body: some View {
        let words = Self.words(for: state)
        StatusLine(words.text, systemImage: words.symbolName).foregroundStyle(.secondary)
    }

    static func words(for state: RecordingBackup) -> (text: String, symbolName: String) {
        state == .backingUp ? ("Backing up", "arrow.up") : ("Waiting to back up", "clock")
    }
}

private extension BackupStatus {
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
