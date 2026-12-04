import FlutterMacOS
import XCTest

final class SmokeTests: XCTestCase {
    func testPluginRegistrationEntryPoint() {
        let _: FlutterPlugin.Type = DebugControlPlaneFlutterPlugin.self
        XCTAssertTrue(DebugControlPlaneFlutterPlugin.responds(to: #selector(DebugControlPlaneFlutterPlugin.register(with:))))
    }
}
