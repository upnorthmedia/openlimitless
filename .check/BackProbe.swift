import ObjectiveC
import UIKit

/// Writes down each press and what the navigation did with it. For a check, never for the app.
@MainActor
enum BackProbe {
    static let file = URL.documentsDirectory.appending(path: "back-probe.txt")
    static func log(_ text: String) {
        let line = Data("\(Date.now.timeIntervalSince1970) \(text)\n".utf8)
        guard let handle = try? FileHandle(forWritingTo: file) else { try? line.write(to: file); return }
        _ = try? handle.seekToEnd()
        try? handle.write(contentsOf: line)
        try? handle.close()
    }
    static func start() {
        try? FileManager.default.removeItem(at: file)
        swap(UIApplication.self, #selector(UIApplication.sendEvent(_:)), #selector(UIApplication.probe_sendEvent(_:)))
        swap(UINavigationController.self, #selector(UINavigationController.popViewController(animated:)), #selector(UINavigationController.probe_pop(animated:)))
        swap(UINavigationController.self, #selector(UINavigationController.setViewControllers(_:animated:)), #selector(UINavigationController.probe_set(_:animated:)))
        swap(UIApplication.self, #selector(UIApplication.sendAction(_:to:from:for:)), #selector(UIApplication.probe_sendAction(_:to:from:for:)))
        log("start")
    }
    private static func swap(_ type: AnyClass, _ one: Selector, _ other: Selector) {
        method_exchangeImplementations(class_getInstanceMethod(type, one)!, class_getInstanceMethod(type, other)!)
    }
}

extension UIApplication {
    @objc func probe_sendEvent(_ event: UIEvent) {
        for touch in event.allTouches ?? [] where touch.phase != .moved && touch.phase != .stationary {
            let place = touch.location(in: nil)
            let busy = (touch.gestureRecognizers ?? []).filter { $0.state != .possible }.map { "\(type(of: $0)):\($0.state.rawValue)" }
            BackProbe.log("touch \(touch.phase.rawValue) at \(Int(place.x)),\(Int(place.y)) in \(touch.view.map { "\(type(of: $0))" } ?? "nothing") late \(Int((ProcessInfo.processInfo.systemUptime - touch.timestamp) * 1000)) ms, \(busy)")
        }
        probe_sendEvent(event)
        for touch in event.allTouches ?? [] where touch.phase == .ended || touch.phase == .cancelled {
            let after = (touch.gestureRecognizers ?? []).filter { $0.state != .possible }.map { "\(type(of: $0)):\($0.state.rawValue)" }
            BackProbe.log("after touch \(after)")
        }
    }
    @objc func probe_sendAction(_ action: Selector, to target: Any?, from sender: Any?, for event: UIEvent?) -> Bool {
        let sent = probe_sendAction(action, to: target, from: sender, for: event)
        BackProbe.log("action \(action) from \(sender.map { "\(type(of: $0))" } ?? "nothing") sent \(sent)")
        return sent
    }
}

extension UINavigationController {
    @objc func probe_pop(animated: Bool) -> UIViewController? {
        let popped = probe_pop(animated: animated)
        BackProbe.log("pop, from \(viewControllers.count + (popped == nil ? 0 : 1)), took \(popped != nil), transition \(transitionCoordinator != nil)")
        return popped
    }
    @objc func probe_set(_ controllers: [UIViewController], animated: Bool) {
        BackProbe.log("set \(viewControllers.count) to \(controllers.count)")
        probe_set(controllers, animated: animated)
    }
}
