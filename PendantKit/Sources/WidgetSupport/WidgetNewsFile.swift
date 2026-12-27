import Foundation

/// The one file the app and the widget share.
public struct WidgetNewsFile: Sendable {
    private let url: URL

    public init(folder: URL) {
        url = folder.appending(path: "widget.json")
    }

    /// Nil in a build signed without the app group.
    public static let shared: WidgetNewsFile? = {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "AppGroup") as? String else { return nil }
        return FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group).map(WidgetNewsFile.init)
    }()

    /// Nil before the app has written anything, and when it can't be read. Neither may look like news.
    public func read() -> WidgetNews? {
        (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode(WidgetNews.self, from: $0) }
    }

    /// What can't be replaced is removed, because after the lock was turned on the old news must not stay.
    public func write(_ news: WidgetNews) throws {
        do {
            try JSONEncoder().encode(news).write(to: url, options: .atomic)
        } catch {
            try? FileManager.default.removeItem(at: url)
            throw error
        }
    }
}
