import XCTest
import WebKit
@testable import TUS

final class OriginTests: XCTestCase {
    func testOrigin() {
        let home = URL(string: "https://desk.test")!
        XCTAssertTrue(allows(home.appendingPathComponent("api/desk"), origin: home))
        for bad in ["https://desk.test.example", "http://desk.test", "https://desk.test:444",
                    "https://name:pass@desk.test", "https://@desk.test", "https://desk.test.",
                    "https://desk.test@other.test", "blob:https://desk.test/a", "data:text/html,Hi"] {
            XCTAssertFalse(allows(URL(string: bad)!, origin: home), bad)
        }
    }

    func testCustomPortAndSetup() throws {
        let home = try XCTUnwrap(privateOrigin("https://desk.test:8443"))
        XCTAssertTrue(allows(URL(string: "https://desk.test:8443/#desk")!, origin: home))
        XCTAssertFalse(allows(URL(string: "https://desk.test")!, origin: home))
        XCTAssertEqual(privateOrigin("https://desk.test:443/"), privateOrigin("https://desk.test"))
        for bad in ["desk.test", "http://desk.test", "https://desk.localhost", "https://127.0.0.1",
                    "https://desk.test/path", "https://desk.test?x", "https://desk.test#",
                    "https://desk.test:0", "https://desk.test:65536", "https://desk.test:045",
                    "https://Desk.test", "https://a@desk.test", "https://desk.test\n"] {
            XCTAssertNil(privateOrigin(bad), bad)
        }
    }

    func testRevoked() {
        XCTAssertTrue(canReveal(active: true, sessionStatus: 200))
        XCTAssertFalse(canReveal(active: false, sessionStatus: 200))
        for status in [0, 204, 301, 401, 403, 503] {
            XCTAssertFalse(canReveal(active: true, sessionStatus: status))
        }
    }

    @MainActor
    func testRulesCompileAndSeparatePorts() async throws {
        let home = try XCTUnwrap(privateOrigin("https://desk.test:8443"))
        let other = try XCTUnwrap(privateOrigin("https://desk.test"))
        XCTAssertNotEqual(profileID(home), profileID(other))
        let rules = try XCTUnwrap(resourceRules(home))
        let list = try await WKContentRuleListStore.default().compileContentRuleList(
            forIdentifier: "TestDesk", encodedContentRuleList: rules)
        XCTAssertNotNil(list)
        let entries = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(rules.utf8)) as? [[String: [String: String]]])
        for (url, allowed) in [("https://desk.test:8443/main.js", true), ("blob:https://desk.test:8443/id", true),
                               ("https://desk.test/api", false), ("https://desk.test:84430/", false),
                               ("https://desk.test.example:8443/", false), ("https://deskXtest:8443/", false),
                               ("https://desk.test:8443@else.test/", false), ("http://desk.test:8443/", false)] {
            let match = entries.last { entry in
                url.range(of: entry["trigger"]!["url-filter"]!, options: .regularExpression) != nil
            }
            XCTAssertEqual(match?["action"]?["type"] == "ignore-previous-rules", allowed, url)
        }
    }

    @MainActor
    func testDelayedDeskModuleInWebKit() async throws {
        let web = WKWebView()
        let delayed = """
            const window = {};
            setTimeout(() => { window.TUS = {resume: async () => {}} }, 120);
            const localStorage = {getItem: () => null};
            const fetch = async () => ({status: 401});
            const document = {
                hidden: false, documentElement: {hasAttribute: () => false},
                querySelector: selector => ({hidden: selector === "#session", hasChildNodes: () => false})
            };
            """
        let status = try await web.callAsyncJavaScript(delayed + "\n" + refreshScript,
            arguments: [:], in: nil, contentWorld: .page)
        XCTAssertEqual(status as? Int, 401, "Cold launch waited for the pairing module")
    }

    @MainActor
    func testForegroundStatusesInWebKit() async throws {
        let web = WKWebView()
        let fixture = """
            let resumed = false;
            const window = {TUS: {resume: async id => {resumed = id === null}}};
            const localStorage = {getItem: () => "fixture"};
            const fetch = async (path, options) => {
                if (!resumed || path !== "/api/session" || options.headers["X-TUS-Proof"] !== "fixture"
                    || options.redirect !== "error" || options.cache !== "no-store") throw Error();
                return {status: fixtureStatus};
            };
            const document = {
                hidden: false, documentElement: {hasAttribute: () => false},
                querySelector: selector => ({hidden: selector === "#session" ? paired === false : paired,
                                             hasChildNodes: () => stale})
            };
            """
        for (status, paired, stale, expected) in [(200, true, true, 200), (403, true, true, 0),
                                                  (403, false, true, 0), (403, false, false, 403),
                                                  (401, false, false, 401), (500, true, true, 0)] {
            let result = try await web.callAsyncJavaScript(fixture + "\n" + refreshScript,
                arguments: ["fixtureStatus": status, "paired": paired, "stale": stale], in: nil, contentWorld: .page)
            XCTAssertEqual(result as? Int, expected)
            XCTAssertEqual(canReveal(active: true, sessionStatus: expected), status == 200)
        }
    }

    @MainActor
    func testSceneCoverAbovePresentedMedia() throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let media = UIWindow(windowScene: scene)
        media.rootViewController = UIViewController()
        media.windowLevel = .alert + 1
        media.isHidden = false
        defer { media.isHidden = true }

        let cover = SceneCover()
        cover.show(over: scene)
        let window = try XCTUnwrap(cover.window)
        XCTAssertTrue(window.windowScene === scene)
        XCTAssertGreaterThan(window.windowLevel, media.windowLevel)
        XCTAssertFalse(window.isHidden)
        XCTAssertTrue(window.isOpaque)
        XCTAssertEqual(window.bounds.size, scene.coordinateSpace.bounds.size)
        cover.show(over: scene)
        XCTAssertTrue(cover.window === window)
        cover.hide()
        XCTAssertTrue(window.isHidden)
        XCTAssertNil(cover.window)
    }
}
