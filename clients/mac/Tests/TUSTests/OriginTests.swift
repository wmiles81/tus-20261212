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
