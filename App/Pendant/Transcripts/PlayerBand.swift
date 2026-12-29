import PendantKit
import SwiftUI
import UIKit

/// The player, in a band at the foot of the page. Along its top edge a thin line says where the audio is.
struct PlayerBand: View {
    let player: RecordingPlayer

    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        VStack(spacing: 0) {
            if textSize.isAccessibilitySize {
                HStack {
                    elapsed
                    Spacer(minLength: 12)
                    length
                }
                .padding(.bottom, 6)
                buttons
            } else {
                HStack(spacing: 0) {
                    elapsed.frame(maxWidth: .infinity, alignment: .leading)
                    buttons
                    length.frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
        }
        .font(.small)
        .monospacedDigit()
        // The line can be pressed as far down as the buttons begin.
        .band(top: PositionLine.height - PositionLine.above, bottom: 4)
        .overlay(alignment: .top) {
            PositionLine(player: player, time: player.time, spoken: time(player.time))
                .frame(height: PositionLine.height)
                .offset(y: -PositionLine.above)
        }
        .background(Color(.band), ignoresSafeAreaEdges: .all)
    }

    private var elapsed: some View { Text(time(player.time)).accessibilityIdentifier("elapsed") }

    /// To the nearest second, like the length in the list.
    private var length: some View { Text(time(player.duration.rounded())).font(.small).foregroundStyle(.secondary) }

    private var buttons: some View {
        HStack(spacing: 22) {
            Button { player.seek(to: player.time - 15) } label: { arrow("Back 15 seconds", systemImage: "gobackward.15") }
            Button {
                if player.isPlaying { player.pause() } else { player.play() }
            } label: {
                Label(player.isPlaying ? "Pause" : "Play", systemImage: player.isPlaying ? "pause.fill" : "play.fill")
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(Color(.onAmber))
                    .frame(width: 48, height: 48)
                    .background(Color(.amber), in: .circle)
                    .contentShape(.rect)
            }
            Button { player.seek(to: player.time + 15) } label: { arrow("Forward 15 seconds", systemImage: "goforward.15") }
        }
        // Any larger, and these would outgrow the play button, which has one size.
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .labelStyle(.iconOnly)
        // Otherwise an arrow takes the band's second color, and looks like one that can't be pressed.
        .symbolRenderingMode(.monochrome)
        .buttonStyle(.plain)
    }

    /// A press counts only inside a button's label, so the room for a finger is part of it.
    private func arrow(_ words: String, systemImage: String) -> some View {
        Label(words, systemImage: systemImage).font(.title2).frame(minWidth: 44, minHeight: 44).contentShape(.rect)
    }

    private func time(_ seconds: TimeInterval) -> String {
        RecordingPlayer.text(for: seconds, showsHours: player.duration >= 3600)
    }
}

/// UIKit's slider, because SwiftUI's can't be drawn as a line from edge to edge. What a finger and VoiceOver do with
/// one is the system's own.
private struct PositionLine: UIViewRepresentable {
    let player: RecordingPlayer
    let time: TimeInterval
    /// `time` for VoiceOver.
    let spoken: String

    /// As high as a finger needs, with the line this far from its top.
    static let height: CGFloat = 44, above: CGFloat = 22

    func makeUIView(context: Context) -> Line {
        let line = Line()
        line.minimumTrackTintColor = UIColor(resource: .amber)
        line.maximumTrackTintColor = UIColor(resource: .unplayed)
        line.setThumbImage(Self.handle, for: .normal)
        line.accessibilityLabel = "Position"
        line.addAction(UIAction { [player] action in
            guard let line = action.sender as? Line else { return }
            player.seek(to: TimeInterval(line.value))
        }, for: .valueChanged)
        return line
    }

    func updateUIView(_ line: Line, context: Context) {
        line.maximumValue = Float(player.duration)
        // The handle stays with the finger that holds it.
        if !line.isTracking { line.value = Float(time) }
        line.accessibilityValue = spoken
    }

    /// A slider is only as high as its handle by itself, and SwiftUI would put that in the middle of the room it has.
    func sizeThatFits(_ proposal: ProposedViewSize, uiView: Line, context: Context) -> CGSize? {
        CGSize(width: proposal.width ?? 0, height: Self.height)
    }

    private static let handle = UIGraphicsImageRenderer(size: CGSize(width: 16, height: 16)).image { context in
        UIColor(resource: .amber).setFill()
        context.cgContext.fillEllipse(in: CGRect(x: 0, y: 0, width: 16, height: 16))
    }

    final class Line: UISlider {
        override func trackRect(forBounds bounds: CGRect) -> CGRect {
            CGRect(x: 0, y: PositionLine.above, width: bounds.width, height: 4)
        }
    }
}
