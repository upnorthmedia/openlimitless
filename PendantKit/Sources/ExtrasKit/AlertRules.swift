import Foundation
import PendantKit
import ServerKit

/// What a notification can be about while nobody looks at the app.
public enum AppAlert: String, Codable, CaseIterable, Sendable {
    case storageNearlyFull, noSync, backupFailing
}

/// What the app knows at one moment, as far as the alerts care.
public struct AlertNews: Equatable, Sendable {
    public enum Backup: Equatable, Sendable {
        /// Not known yet, such as right after the app started.
        case unknown
        case noServer
        case done
        /// Not all of it is confirmed, whether or not a backup runs.
        case waiting
    }

    /// Nil while a sync may still make room, and without a link.
    public var isStorageNearlyFull: Bool?
    public var lastSync: Date?
    public var hasPendant: Bool
    public var backup: Backup
    /// When the server last confirmed something. Others can still wait then.
    public var lastBackup: Date?
    /// Whether the server stopped accepting this iPhone, with or without something to back up. Nil when that
    /// can't be read.
    public var isRefused: Bool?

    public init(
        pendant: PendantSnapshot, lastSync: Date?, hasPendant: Bool, backup: BackupStatus?, lastBackup: Date?,
        server: ServerConnection.State
    ) {
        if pendant.link == .connected, let storage = pendant.storage {
            isStorageNearlyFull = switch pendant.sync {
            case .finished, .failed: storage.isNearlyFull
            case .idle, .running: storage.isNearlyFull ? nil : false
            }
        }
        self.lastSync = lastSync
        self.hasPendant = hasPendant
        self.backup = switch backup {
        case nil: server == .notPaired ? .noServer : .unknown
        case .backedUp: .done
        case .backingUp, .waiting, .serverNotReachable: .waiting
        }
        self.lastBackup = lastBackup
        isRefused = switch server {
        case .refused: true
        case .paired, .notPaired: false
        case .unreadable: nil
        }
    }
}

/// When each alert is due. It remembers what the next launch of the app can't see for itself.
///
/// Every alert gets its time ahead, so iOS shows it even when the app isn't running by then, which is
/// when nothing syncs or backs up.
public struct AlertRules: Codable, Equatable, Sendable {
    public struct Waits: Sendable {
        public var day: TimeInterval
        /// The pendant can take minutes to report the room that a sync made.
        public var storage: TimeInterval

        public init(day: TimeInterval = 24 * 3600, storage: TimeInterval = 10 * 60) {
            self.day = day
            self.storage = storage
        }
    }

    public struct Due: Codable, Equatable, Sendable {
        public let at: Date
        public let words: AlertWords

        public init(at: Date, words: AlertWords) {
            self.at = at
            self.words = words
        }
    }

    /// When there was last no pendant to follow. A sync from before was another one's.
    private var pendantLeft: Date?
    private(set) var lastSync: Date?
    private var nearlyFullSince: Date?
    /// When an alert about it was last shown and is over. `AlertPlan` knows what was.
    var nearlyFullTold: Date?
    private var notBackedUpSince: Date?
    private var refusedSince: Date?

    public init() {}

    mutating func hear(_ news: AlertNews, at now: Date) {
        if news.hasPendant {
            if let sync = news.lastSync, sync > pendantLeft ?? .distantPast { lastSync = max(lastSync ?? sync, sync) }
            if let isStorageNearlyFull = news.isStorageNearlyFull {
                nearlyFullSince = isStorageNearlyFull ? nearlyFullSince ?? now : nil
            }
        } else {
            if lastSync != nil || pendantLeft == nil { pendantLeft = now }
            (lastSync, nearlyFullSince, nearlyFullTold) = (nil, nil, nil)
        }
        switch news.backup {
        case .unknown: break
        case .noServer, .done: notBackedUpSince = nil
        case .waiting:
            let since = notBackedUpSince ?? now, confirmed = news.lastBackup ?? since
            // A running backup confirms many times a second, and each new time makes a new notification.
            notBackedUpSince = confirmed.timeIntervalSince(since) > 60 ? confirmed : since
        }
        if let isRefused = news.isRefused { refusedSince = isRefused ? refusedSince ?? now : nil }
    }

    /// Nil while there is nothing to say. A time that has passed stands for an alert already given.
    /// - Parameter on: when the person turned this alert on. What went on before then counts from there.
    func due(_ alert: AppAlert, on: Date, waits: Waits) -> Due? {
        switch alert {
        case .storageNearlyFull:
            nearlyFullSince.map {
                // Never twice within a day, however often the pendant fills up and is cleared.
                let earliest = nearlyFullTold.map { $0 + waits.day } ?? .distantPast
                return Due(at: max(max($0, on) + waits.storage, earliest), words: .storageNearlyFull)
            }
        case .noSync:
            lastSync.map { Due(at: max($0, on) + waits.day, words: .noSync) }
        case .backupFailing:
            if let refusedSince {
                Due(at: max(refusedSince, on), words: .serverRefuses)
            } else {
                notBackedUpSince.map { Due(at: max($0, on) + waits.day, words: .noBackup) }
            }
        }
    }
}

/// A banner shows two lines of the body, about 80 letters.
public struct AlertWords: Codable, Equatable, Sendable {
    public let title: String?
    public let body: String

    public init(title: String?, body: String) {
        self.title = title
        self.body = body
    }

    static let storageNearlyFull = AlertWords(
        title: "Pendant storage is nearly full",
        body: "It stops recording when it's full. Open Wordfob to see what to do."
    )
    static let noSync = AlertWords(
        title: "No sync for a day",
        body: "Anything recorded since is only on your pendant. Open Wordfob near it."
    )
    static let noBackup = AlertWords(
        title: "No backup for a day",
        body: "Anything recorded since is only on this iPhone. Open Wordfob to see why."
    )
    static let serverRefuses = AlertWords(
        title: "Your server refuses this iPhone",
        body: "New recordings stay only on this iPhone. Connect again with a new code."
    )
    /// All that a notification says while the app's lock is on. iOS puts the app's name above it.
    public static let locked = AlertWords(title: nil, body: "Something needs you. Unlock Wordfob to see it in Settings.")
}
