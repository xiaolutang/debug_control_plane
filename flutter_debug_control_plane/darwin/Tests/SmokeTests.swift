import XCTest

final class SmokeTests: XCTestCase {
    #if TRANSPORT_TESTS
    func testTransportConstruction() {
        XCTAssertNotIdentical(HubTransport(), HubTransport())
    }
    #else
    func testRegistryConstruction() {
        XCTAssertNotIdentical(HubRegistry(), HubRegistry())
    }
    #endif
}
