import Foundation
import Observation

public enum OwnerAnswer: Equatable, Sendable {
    case isOwner
    case notRecognized
    /// The person or the system closed the question.
    case canceled
    /// Without a passcode an iPhone can't tell anyone apart.
    case noPasscode
}

/// Face ID, Touch ID or the passcode, or a stand-in.
@MainActor public protocol OwnerCheck: AnyObject {
    func ask(_ reason: String) async -> OwnerAnswer
    /// Takes back a question that is still open.
    func cancel()
}

/// Hides the app until its owner has unlocked it. Everything that isn't a clear yes leaves it locked.
@MainActor @Observable
public final class AppLock {
    public enum Problem: Equatable, Sendable {
        case notRecognized
        case noPasscode
        /// The setting could not be written, so nothing changed.
        case cannotSave
    }

    public private(set) var isOn: Bool
    /// Whether the owner has yet to unlock the app.
    public private(set) var isLocked: Bool
    public private(set) var problem: Problem?
    public private(set) var isAsking = false

    /// Whether to hide what is on the screen. That includes an unlocked app that isn't in front, because
    /// iOS takes its picture for the app switcher then.
    public var isCovering: Bool { isOn && (isLocked || !isInFront) }

    private var isInFront = false
    @ObservationIgnored private let setting: LockSetting
    @ObservationIgnored private let check: any OwnerCheck
    /// Face ID's own sheet takes the app out of the front and back. Asking on each return would never end.
    @ObservationIgnored private var hasAskedByItself = false
    /// An answer counts only for the question that is still open.
    @ObservationIgnored private var question: UUID?

    public init(setting: LockSetting, check: any OwnerCheck) {
        self.setting = setting
        self.check = check
        let isOn = setting.isOn
        self.isOn = isOn
        isLocked = isOn
    }

    public func cameToTheFront() {
        isInFront = true
        guard isLocked, !hasAskedByItself else { return }
        hasAskedByItself = true
        Task { await unlock() }
    }

    public func leftTheFront() {
        isInFront = false
    }

    public func wentToTheBackground() {
        isInFront = false
        if isOn {
            isLocked = true
            problem = nil
            hasAskedByItself = false
        }
        guard question != nil else { return }
        question = nil
        isAsking = false
        check.cancel()
    }

    public func unlock() async {
        guard isLocked, await isOwner("Unlock your recordings") else { return }
        isLocked = false
    }

    /// Both ways take the owner: on, so that nobody is locked out by a lock they can't open.
    public func turn(on: Bool) async {
        guard on != isOn, !isLocked, await isOwner(on ? "Turn on the lock" : "Turn off the lock") else { return }
        do {
            try setting.set(on)
            isOn = on
        } catch {
            problem = .cannotSave
        }
    }

    private func isOwner(_ reason: String) async -> Bool {
        guard question == nil else { return false }
        let id = UUID()
        question = id
        isAsking = true
        problem = nil
        let answer = await check.ask(reason)
        guard question == id else { return false }
        question = nil
        isAsking = false
        switch answer {
        case .isOwner: return true
        case .canceled: break
        case .notRecognized: problem = .notRecognized
        case .noPasscode: problem = .noPasscode
        }
        return false
    }
}

/// On while an empty file exists. After a restart, and until its passcode has been typed once, an iPhone can
/// start the app but not read its files or settings. That a file is there can always be seen, so an app
/// started then doesn't take its lock for off.
public struct LockSetting: Sendable {
    private let url: URL

    public init(folder: URL) {
        url = folder.appending(path: "locked")
    }

    public var isOn: Bool {
        url.withUnsafeFileSystemRepresentation { path in
            guard let path else { return true }
            return access(path, F_OK) == 0 || errno != ENOENT
        }
    }

    func set(_ on: Bool) throws {
        guard on != isOn else { return }
        if on {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data().write(to: url)
        } else {
            try FileManager.default.removeItem(at: url)
        }
    }
}
