// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TUS",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "TUS"),
        .testTarget(name: "TUSTests", dependencies: ["TUS"])
    ]
)
