import Observation
import SampleRecordings
import SwiftUI

/// Whether the sample recordings are on screen. They lie over the app, which goes on underneath
/// untouched, so leaving them returns to exactly where the person was.
@MainActor @Observable
final class SampleMode {
    struct Shown: Identifiable {
        let id = UUID()
        let recordings: SampleRecordings
        let model: AppModel
    }

    private(set) var shown: Shown?
    /// Why they could not be opened, such as an iPhone without any room left.
    var problem: String?

    /// The samples to delete once they are off the screen.
    @ObservationIgnored private var toClose: AppModel?
    @ObservationIgnored private var isOpening = false
    @ObservationIgnored private var afterLeaving: () -> Void = {}

    func open() {
        guard shown == nil, toClose == nil, !isOpening else { return }
        isOpening = true
        Task {
            do {
                let recordings = try await SampleRecordings()
                let model = AppModel(samples: recordings)
                toClose = model
                shown = Shown(recordings: recordings, model: model)
            } catch {
                problem = error.localizedDescription
            }
            isOpening = false
        }
    }

    /// - Parameter next: runs once the app underneath can be used again, or now if it can be.
    func leave(then next: @escaping () -> Void = {}) {
        guard shown != nil else { return next() }
        afterLeaving = next
        shown = nil
    }

    fileprivate func hasLeft() {
        let model = toClose
        toClose = nil
        Task { await model?.closeSamples() }
        afterLeaving()
        afterLeaving = {}
    }
}

extension View {
    /// Lays the samples over the app while they are open.
    func showsSamples() -> some View { modifier(SamplePresenter()) }
}

private struct SamplePresenter: ViewModifier {
    @Environment(SampleMode.self) private var samples

    func body(content: Content) -> some View {
        @Bindable var samples = samples
        content
            // SwiftUI leaves the covered screens to VoiceOver, where real recordings would be among the
            // samples, and `accessibilityHidden` has no effect on a TabView.
            .onChange(of: samples.shown != nil) { _, isCovered in
                for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
                    // The lock's cover is a window of its own, above these. Hidden, nobody could unlock with VoiceOver.
                    for window in scene.windows where window.windowLevel == .normal {
                        window.rootViewController?.view.accessibilityElementsHidden = isCovered
                    }
                }
            }
            .fullScreenCover(item: Binding(get: { samples.shown }, set: { if $0 == nil { samples.leave() } }), onDismiss: samples.hasLeft) {
                SampleScreens(samples: $0)
            }
            .alert(
                "Can't open the samples", isPresented: Binding(get: { samples.problem != nil }, set: { if !$0 { samples.problem = nil } })
            ) {
                Button("Close", role: .cancel) {}
            } message: {
                Text(samples.problem ?? "")
            }
    }
}

/// The app's own screens over the samples, under a line that always says so.
///
/// Whatever the app keeps for the person's own recordings and hands to its screens needs a
/// counterpart here. One that is forgotten would show or keep a sample among the real ones.
private struct SampleScreens: View {
    let samples: SampleMode.Shown

    var body: some View {
        VStack(spacing: 0) {
            SampleBanner()
            MainTabs()
        }
        .followsSummaries(in: samples.recordings.transcripts)
        .environment(samples.model)
        .environment(samples.recordings.server)
        .environment(\.transcripts, samples.recordings.transcripts)
        // The accent color is set on the app's own screens, and these are presented apart from them.
        .tint(Color(.accent))
    }
}

private struct SampleBanner: View {
    @Environment(SampleMode.self) private var samples

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack {
                title
                Spacer()
                leave
            }
            VStack(alignment: .leading, spacing: 0) {
                title.padding(.top, 8)
                leave
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // It stays on screen, so any larger and it would take the room the samples need.
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
        .onTheBand()
        .background(Color(.band), ignoresSafeAreaEdges: [.top, .horizontal])
        .overlay(alignment: .bottom) {
            Hairline()
                .foregroundStyle(.primary, .secondary, Color(.hairline))
                .environment(\.colorScheme, .dark)
                .ignoresSafeArea(edges: .horizontal)
        }
    }

    private var title: some View {
        Text("Sample recordings").font(.detail).lineLimit(1)
    }

    private var leave: some View {
        Button("Leave samples") { samples.leave() }
            .font(.detailStrong)
            .lineLimit(1)
            .frame(minHeight: 44)
            .contentShape(.rect)
            .buttonStyle(.plain)
    }
}
