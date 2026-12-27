import Foundation

/// The pages about privacy that Settings opens, each in one place to change.
///
/// Both are on docs/privacy.md: the page is the privacy policy, and one of its sections the guidance on consent.
enum PrivacyPages {
    static let policy = URL(string: "https://github.com/upnorthmedia/openlimitless/blob/main/docs/privacy.md")!
    static let recordingOthers = URL(string: "https://github.com/upnorthmedia/openlimitless/blob/main/docs/privacy.md#recording-other-people")!
}
