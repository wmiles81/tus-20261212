import XCTest
@testable import TUS

final class OriginTests: XCTestCase {
    func testOrigin() {
        XCTAssertTrue(DeskView.allows(URL(string: "http://127.0.0.1:8765/")!))
        XCTAssertTrue(DeskView.allows(URL(string: "http://127.0.0.1:8765/#agents/C1")!))
        XCTAssertFalse(DeskView.allows(URL(string: "http://127.0.0.1:8766/")!))
        XCTAssertFalse(DeskView.allows(URL(string: "https://example.invalid/")!))
        for origin in ["http://127.0.0.1", "http://127.0.0.1:8765@example.invalid",
                       "http://owner@127.0.0.1:8765", "http://localhost:8765",
                       "https://127.0.0.1:8765", "file:///tmp/page", "javascript:void(0)"] {
            XCTAssertFalse(DeskView.allows(URL(string: origin)!))
        }
    }
}

extension OriginTests {
    func testClientOrigin() {
        let origin = URL(string: "https://desk.test")!
        XCTAssertTrue(DeskView.allows(origin.appendingPathComponent("api/desk"), enrolledOrigin: origin))
        XCTAssertTrue(DeskView.allows(URL(string: "https://desk.test:443/#agents")!, enrolledOrigin: origin))
        for bad in ["https://desk.test.example", "https://desk.test:444", "http://desk.test",
                    "https://user@desk.test", "https://@desk.test", "http://127.0.0.1:8765/"] {
            XCTAssertFalse(DeskView.allows(URL(string: bad)!, enrolledOrigin: origin))
        }
        XCTAssertFalse(DeskView.allows(origin))
        for bad in ["http://desk.test", "https://desk.test/a", "https://desk.test?", "https://desk.test#",
                    "https://desk.test:0", "https://desk.test:65536", "https://user@desk.test",
                    "https://localhost", "https://127.0.0.1", "https://desk.test\n"] {
            XCTAssertNil(DeskView.privateOrigin(bad))
        }
        XCTAssertEqual(DeskView.privateOrigin("https://desk.test:8443/")?.port, 8443)
    }
}

import AppKit
import Network
import SwiftUI
import WebKit

// Test-only trust for an isolated, ephemeral TLS peer. Production uses system trust.
private final class SyntheticDesk: DeskView.Coordinator {
    func webView(_ view: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.host == "desk.test", let trust = challenge.protectionSpace.serverTrust
        else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

extension OriginTests {
    @MainActor
    func testFilePickerRequiresTrustedTopFrameAndPage() async throws {
        let other = URL(string: "https://desk.test:443/")!
        for origin in [DeskView.desk, URL(string: "https://desk.test:8443/")!] {
            let coordinator = DeskView.Coordinator(failed: .constant(false), origin: origin)
            let page = URL(string: "#C1", relativeTo: origin)!.absoluteURL
            func allowed(_ frame: URL?, _ current: URL?, main: Bool = true, directories: Bool = false) -> Bool {
                coordinator.allowsFilePicker(mainFrame: main, frameURL: frame, pageURL: current, directories: directories)
            }
            XCTAssertTrue(allowed(origin, page))
            XCTAssertFalse(allowed(origin, page, main: false))
            XCTAssertFalse(allowed(origin, page, directories: true))
            XCTAssertFalse(allowed(other, page))
            XCTAssertFalse(allowed(origin, other))
            XCTAssertFalse(allowed(nil, page))
            XCTAssertFalse(allowed(origin, nil))
        }
    }

    @MainActor
    func testFilePickerReturnsOnlyConfirmedRegularFiles() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let files = ["one.bin", "two.bin"].map { dir.appendingPathComponent($0) }
        for file in files { try Data([0, 255, 1]).write(to: file) }
        func result(_ urls: [URL], _ response: NSApplication.ModalResponse = .OK, multiple: Bool = true) -> [URL]? {
            DeskView.Coordinator.selectedFiles(urls, response: response, multiple: multiple)
        }
        XCTAssertEqual(result(files), files)
        XCTAssertEqual(result([files[0]], multiple: false), [files[0]])
        XCTAssertNil(result(files, multiple: false))
        XCTAssertNil(result(files, .cancel))
        XCTAssertNil(result(files, .abort))
        XCTAssertNil(result([]))
        XCTAssertNil(result(files + [dir]))
        XCTAssertNil(result([DeskView.desk]))
    }

    @MainActor
    func testWebKitRedirectAndSubrequests() async throws {
        guard #available(macOS 14, *) else { throw XCTSkip("Test proxy requires macOS 14") }
        _ = NSApplication.shared
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let server = Process()
        server.currentDirectoryURL = dir
        server.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        let root = (0..<5).reduce(URL(fileURLWithPath: #filePath)) { path, _ in path.deletingLastPathComponent() }
        server.arguments = [root.appendingPathComponent("tests/webkit_proxy.py").path]
        try server.run()
        defer { server.terminate(); server.waitUntilExit() }
        func seen(_ name: String) -> Bool { FileManager.default.fileExists(atPath: dir.appendingPathComponent(name).path) }
        for _ in 0..<100 where !seen("port") && server.isRunning { try await Task.sleep(nanoseconds: 50000000) }
        let port = try String(contentsOf: dir.appendingPathComponent("port"), encoding: .utf8)
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.websiteDataStore.proxyConfigurations = [
            ProxyConfiguration(httpCONNECTProxy: .hostPort(host: "127.0.0.1", port: try XCTUnwrap(NWEndpoint.Port(port))))
        ]
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600), configuration: config)
        let origin = try XCTUnwrap(DeskView.privateOrigin("https://desk.test"))
        let coordinator = SyntheticDesk(failed: .constant(false), origin: origin)
        coordinator.load(view)
        XCTAssertTrue(view.uiDelegate === coordinator)
        XCTAssertTrue(coordinator.responds(to: #selector(WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:))))
        for _ in 0..<120 where !seen("jump") { try await Task.sleep(nanoseconds: 50000000) }
        try await Task.sleep(nanoseconds: 400000000)
        XCTAssertTrue(seen("image"))
        XCTAssertTrue(seen("jump"))
        XCTAssertFalse(seen("leak"))
        withExtendedLifetime(coordinator) { view.stopLoading() }
    }
}
