import Foundation

/// What the person chose for alerts, shortcuts and the widget. The lock keeps its own, see `LockSetting`.
public struct ExtrasSettings: Codable, Equatable, Sendable {
    public var alerts = AlertPlan()
    /// On from the start: nothing runs until somebody asks Siri or adds a shortcut or the widget.
    public var shortcutsAreOn = true
    public var widgetIsOn = true

    public init() {}
}

public struct ExtrasSettingsFile: Sendable {
    private let url: URL

    public init(folder: URL) {
        url = folder.appending(path: "extras.json")
    }

    /// Throws while the file is there and can't be read, as after a restart until the iPhone's passcode has been
    /// typed. Starting over then would forget the choices. One that makes no sense does start over.
    public func read() throws -> ExtrasSettings {
        let data: Data
        do { data = try Data(contentsOf: url) } catch CocoaError.fileReadNoSuchFile { return ExtrasSettings() }
        return (try? JSONDecoder().decode(ExtrasSettings.self, from: data)) ?? ExtrasSettings()
    }

    public func write(_ settings: ExtrasSettings) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try JSONEncoder().encode(settings).write(to: url, options: .atomic)
    }
}
