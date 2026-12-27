import ExtrasKit
import LocalAuthentication

/// Asks iOS who is there: Face ID or Touch ID, then the passcode.
@MainActor final class DeviceOwnerCheck: OwnerCheck {
    private var context: LAContext?

    func ask(_ reason: String) async -> OwnerAnswer {
        // A used one would repeat its last answer without asking.
        let context = LAContext()
        self.context = context
        do {
            return try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) ? .isOwner : .notRecognized
        } catch LAError.passcodeNotSet {
            return .noPasscode
        } catch LAError.userCancel, LAError.appCancel, LAError.systemCancel {
            return .canceled
        } catch {
            return .notRecognized
        }
    }

    func cancel() {
        context?.invalidate()
    }
}

enum OwnerChecks {
    @MainActor static func make() -> any OwnerCheck {
        #if targetEnvironment(simulator)
        // A simulator takes any passcode, and can't be without one.
        if ProcessInfo.processInfo.arguments.contains("-NoPasscode") { return NoPasscode() }
        #endif
        return DeviceOwnerCheck()
    }

    /// What this iPhone knows its owner by.
    static let method: Method = {
        let context = LAContext()
        // The kind is known only after this, whatever it answers.
        _ = context.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil)
        return switch context.biometryType {
        case .faceID: .faceID
        case .touchID: .touchID
        default: .passcode
        }
    }()

    enum Method {
        case faceID, touchID, passcode

        var name: String {
            switch self {
            case .faceID: "Face ID"
            case .touchID: "Touch ID"
            case .passcode: "passcode"
            }
        }

        var symbolName: String {
            switch self {
            case .faceID: "faceid"
            case .touchID: "touchid"
            case .passcode: "lock"
            }
        }
    }
}

#if targetEnvironment(simulator)
private final class NoPasscode: OwnerCheck {
    func ask(_ reason: String) async -> OwnerAnswer { .noPasscode }
    func cancel() {}
}
#endif
