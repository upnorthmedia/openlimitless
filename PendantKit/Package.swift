// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "PendantKit",
    platforms: [.iOS(.v18), .macOS(.v15)],
    products: [
        .library(name: "PendantKit", targets: ["PendantKit"]),
        .library(name: "PendantSimulator", targets: ["PendantSimulator"]),
        .library(name: "ServerKit", targets: ["ServerKit"]),
        .library(name: "SampleRecordings", targets: ["SampleRecordings"]),
        .library(name: "ExtrasKit", targets: ["ExtrasKit"]),
        .library(name: "WidgetSupport", targets: ["WidgetSupport"]),
    ],
    targets: [
        .target(name: "PendantKit"),
        .target(name: "PendantSimulator", dependencies: ["PendantKit"], resources: [.copy("Resources/speech.opuspackets")]),
        .target(name: "ServerKit", dependencies: ["PendantKit"]),
        .target(
            name: "SampleRecordings",
            dependencies: ["PendantKit", "PendantSimulator", "ServerKit"],
            exclude: ["Resources/README.md"],
            resources: [
                .copy("Resources/samples.json"), .copy("Resources/kitchen.opuspackets"), .copy("Resources/garage.opuspackets"),
                .copy("Resources/quiet.opuspackets"),
            ]
        ),
        .target(name: "ExtrasKit", dependencies: ["PendantKit", "ServerKit", "WidgetSupport"]),
        .target(name: "WidgetSupport"),
        // What the test targets share. No product has it, so the app never builds it.
        .target(name: "TestSupport", path: "Tests/TestSupport"),
        .testTarget(
            name: "PendantKitTests",
            dependencies: ["PendantKit", "PendantSimulator", "TestSupport"],
            resources: [.copy("Fixtures")]
        ),
        .testTarget(name: "ServerKitTests", dependencies: ["ServerKit", "PendantSimulator", "TestSupport"]),
        .testTarget(name: "SampleRecordingsTests", dependencies: ["SampleRecordings", "TestSupport"]),
        .testTarget(name: "ExtrasKitTests", dependencies: ["ExtrasKit", "TestSupport"]),
    ]
)
