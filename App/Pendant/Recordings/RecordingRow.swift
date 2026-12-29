import PendantKit
import ServerKit
import SwiftUI

/// When a recording was made and how long it ran, and beside that what it is about and who spoke.
struct RecordingRow: View {
    let recording: Recording
    /// How many things to do were said in it.
    let toDos: Int

    @Environment(AppModel.self) private var model
    @Environment(RecordingSummaries.self) private var summaries
    @Environment(\.dynamicTypeSize) private var textSize
    @Environment(\.editMode) private var editMode

    var body: some View {
        let title = summaries.title(of: recording.key, without: model.hidden)
        let people = summaries.people(in: recording.key, without: model.hidden)
        let backup = model.backup?.state(of: recording)
        let status = title == nil ? status(backup) : nil
        Ledger {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                VStack(alignment: .leading, spacing: 5) {
                    if let title { Text(title).font(.rowTitle).fixedSize(horizontal: false, vertical: true) }
                    if let status {
                        StatusLine(status.text, systemImage: status.symbolName).foregroundStyle(.secondary)
                    } else if title == nil {
                        // Nothing says what it is about, so its length is what tells it from the others. Gray, or it
                        // would read as its title.
                        Text(length).font(.words).monospacedDigit().foregroundStyle(.secondary)
                    }
                    if people.isEmpty {
                        // Alone under a title the count is a detail, or it would read as a second title.
                        if toDos > 0 { Text(toDoCount).font(.detail).foregroundStyle(.secondary) }
                    } else {
                        ViewThatFits(in: .horizontal) {
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                names(people)
                                Spacer(minLength: 0)
                                count
                            }
                            VStack(alignment: .leading, spacing: 4) {
                                names(people)
                                count
                            }
                        }
                    }
                    if saysBackup(title), let backup, backup != .backedUp { BackupLabel(state: backup) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                // While recordings are picked, a row leads nowhere.
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.secondary)
                    .opacity(editMode?.wrappedValue.isEditing == true ? 0 : 1)
            }
        } lead: {
            // Beside "Encrypted" there is no length to show.
            let showsLength = title != nil || status != nil && !isEncrypted
            if textSize.isAccessibilitySize {
                Text(showsLength ? "\(recording.title.whole), \(length)" : recording.title).font(.detailStrong).monospacedDigit()
            } else {
                VStack(alignment: .leading, spacing: 3) {
                    Text(recording.title).font(.detailStrong).monospacedDigit()
                    if showsLength { Text(length).font(.small).monospacedDigit().foregroundStyle(.secondary) }
                }
            }
        }
        .padding(.vertical, 14)
        .padding(.horizontal, Grid.margin)
        .contentShape(.rect)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken(title, people, status?.text, backup))
    }

    private var isEncrypted: Bool { recording.duration == 0 }

    private var length: String { isEncrypted ? "Encrypted" : recording.durationText.whole }

    private var toDoCount: String { toDos == 1 ? "1 to-do" : "\(toDos) to-dos" }

    @ViewBuilder private var count: some View {
        if toDos > 0 { Text(toDoCount).font(.detailStrong).fixedSize() }
    }

    private func names(_ people: [String]) -> some View {
        Text(people.joined(separator: ", ")).font(.detail).foregroundStyle(.secondary)
            .lineLimit(textSize.isAccessibilitySize ? nil : 1)
    }

    /// Whether what is left to send stands apart. Otherwise it is the status, which is what the words wait for.
    private func saysBackup(_ title: String?) -> Bool { title != nil || isEncrypted }

    /// What stands where the title would, in the fixed words of `DESIGN.md`.
    private func status(_ backup: RecordingBackup?) -> (text: String, symbolName: String)? {
        if isEncrypted { return ("Encrypted", "lock") }
        // Until the server has all of it, that is what its words wait for.
        if let backup, backup != .backedUp { return BackupLabel.words(for: backup) }
        return switch summaries.missingTranscript(of: recording.key) {
        case .failed: ("Could not transcribe", "exclamationmark.triangle")
        case .none?, .queued, .running: ("Transcript not ready", "clock")
        case .ready, nil: nil
        }
    }

    /// What it is about first, because that is what somebody listens for.
    private func spoken(_ title: String?, _ people: [String], _ status: String?, _ backup: RecordingBackup?) -> String {
        [
            title, people.isEmpty ? nil : people.formatted(), toDos > 0 ? toDoCount : nil,
            status, recording.title, isEncrypted ? nil : recording.durationText,
            backup == .backedUp ? "Backed up" : saysBackup(title) ? backup.map { BackupLabel.words(for: $0).text } : nil,
        ].compactMap(\.self).joined(separator: ", ")
    }
}
