import SwiftUI

/// The pendant of the logo: a cord, open at the bottom, and the disc below it. `design/logo` has the same shapes.
struct PendantMark: View {
    var body: some View {
        Canvas { context, size in
            let fit = CGAffineTransform(scaleX: size.width / 256, y: size.width / 256)
            var cord = Path()
            cord.move(to: CGPoint(x: 90, y: 157))
            cord.addCurve(to: CGPoint(x: 48, y: 78), control1: CGPoint(x: 70, y: 127), control2: CGPoint(x: 48, y: 112))
            cord.addCurve(to: CGPoint(x: 128, y: 26), control1: CGPoint(x: 48, y: 46), control2: CGPoint(x: 88, y: 26))
            cord.addCurve(to: CGPoint(x: 208, y: 78), control1: CGPoint(x: 168, y: 26), control2: CGPoint(x: 208, y: 46))
            cord.addCurve(to: CGPoint(x: 166, y: 157), control1: CGPoint(x: 208, y: 112), control2: CGPoint(x: 186, y: 127))
            let line = StrokeStyle(lineWidth: 28 * size.width / 256, lineCap: .round)
            context.stroke(cord.applying(fit), with: .style(.primary), style: line)
            context.fill(Path(ellipseIn: CGRect(x: 90, y: 168, width: 76, height: 76)).applying(fit), with: .color(Color(.amber)))
        }
        .aspectRatio(1, contentMode: .fit)
        .accessibilityHidden(true)
    }
}
