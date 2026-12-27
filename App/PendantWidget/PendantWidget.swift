import SwiftUI
import WidgetKit
import WidgetSupport

@main
struct PendantWidgets: WidgetBundle {
    var body: some Widget { PendantWidget() }
}

/// The pendant's battery, when it last synced and where the backup stands.
struct PendantWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "pendant", provider: Provider()) { entry in
            WidgetFace(entry: entry).containerBackground(.background, for: .widget).widgetURL(PendantNews.link)
        }
        .configurationDisplayName("Pendant")
        .description("Its battery, the last sync and your backup.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

struct Entry: TimelineEntry {
    let date: Date
    /// Nil before the app has written anything.
    let news: WidgetNews?
}

struct Provider: TimelineProvider {
    /// What the list of widgets shows. Made up, because nobody has a pendant connected yet or an app that is locked.
    private static let example = PendantNews(
        battery: .init(percent: 82, isCharging: false), batteryAsOf: .now, lastSync: .now, backup: .backedUp
    )

    func placeholder(in context: Context) -> Entry { Entry(date: .now, news: .pendant(Self.example)) }

    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
        completion(Entry(date: .now, news: context.isPreview ? .pendant(Self.example) : WidgetNewsFile.shared?.read()))
    }

    /// The app has the widget drawn again when there is news. Between that, only the day changes.
    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        let news = WidgetNewsFile.shared?.read(), now = Date.now
        let later = if case .pendant(let pendant) = news { pendant.changes(after: now) } else { [Date]() }
        completion(Timeline(entries: ([now] + later).map { Entry(date: $0, news: news) }, policy: .never))
    }
}

struct WidgetFace: View {
    let entry: Entry

    var body: some View {
        switch entry.news {
        case .pendant(let pendant) where pendant.lastSync != nil || pendant.battery(at: entry.date) != nil:
            PendantFace(pendant: pendant, now: entry.date)
        case .pendant, nil: Notice("Open Wordfob to connect your pendant", systemImage: "waveform")
        case .locked: Notice("Wordfob is locked", systemImage: "lock")
        case .off: Notice("Turned off in Wordfob's Settings", systemImage: "widget.small")
        }
    }
}

/// One thing to say instead of the pendant's state.
private struct Notice: View {
    let text: String
    let systemImage: String

    init(_ text: String, systemImage: String) {
        self.text = text
        self.systemImage = systemImage
    }

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: systemImage).font(.title2).foregroundStyle(.secondary).accessibilityHidden(true)
            Text(text).font(.subheadline).multilineTextAlignment(.center).minimumScaleFactor(0.7)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct PendantFace: View {
    let pendant: PendantNews
    let now: Date

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text("Pendant").font(.headline)
                Spacer()
                if let battery = pendant.battery(at: now) {
                    HStack(spacing: 4) {
                        Image(systemName: battery.symbolName).foregroundStyle(battery.isLow ? .red : .secondary)
                        Text("\(battery.percent)%").monospacedDigit()
                    }
                    .font(.subheadline)
                    .layoutPriority(1)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(battery.spoken)
                }
            }
            Spacer(minLength: 8)
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .lastTextBaseline, spacing: 16) {
                    lastSync
                    Spacer(minLength: 0)
                    backup
                }
                VStack(alignment: .leading, spacing: 0) {
                    lastSync
                    if pendant.backup != nil { Spacer(minLength: 8) }
                    backup
                }
            }
        }
        .lineLimit(1)
        .minimumScaleFactor(0.7)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    @ViewBuilder private var lastSync: some View {
        if let lastSync = pendant.lastSync {
            VStack(alignment: .leading, spacing: 0) {
                Text("Last sync").font(.footnote).foregroundStyle(.secondary)
                Text(lastSync.dayAndTime(seenAt: now)).font(.subheadline.weight(.semibold))
            }
        }
    }

    @ViewBuilder private var backup: some View {
        if let backup = pendant.backup {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: backup.symbolName).foregroundStyle(.secondary).accessibilityHidden(true)
                // The small widget has no room for the longest of these in one line.
                Text(backup.text).lineLimit(2)
            }
            .font(.subheadline)
        }
    }
}
