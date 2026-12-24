// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "PendantKit",
    platforms: [.iOS(.v18), .macOS(.v15)],
    products: [
        .library(name: "PendantKit", targets: ["PendantKit"]),
        .library(name: "PendantSimulator", targets: ["PendantSimulator"]),
    ],
    targets: [
        .target(name: "PendantKit"),
        .target(name: "PendantSimulator", dependencies: ["PendantKit"], resources: [.copy("Resources/speech.opuspackets")]),
        .testTarget(
            name: "PendantKitTests",
            dependencies: ["PendantKit", "PendantSimulator"],
            resources: [.copy("Fixtures")]
        ),
    ]
)
