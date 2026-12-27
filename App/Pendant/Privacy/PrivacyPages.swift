import Foundation

/// The pages about privacy that Settings opens, each in one place to change.
///
/// Both show the plain facts until there is a privacy policy and guidance on consent to open instead.
enum PrivacyPages {
    static let policy = URL(string: "https://github.com/upnorthmedia/openlimitless/blob/main/docs/privacy.md")!
    static let recordingOthers = URL(string: "https://github.com/upnorthmedia/openlimitless/blob/main/docs/privacy.md#recording-other-people")!
}
