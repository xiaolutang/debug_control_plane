import XCTest

final class HubProtocolTests: XCTestCase {
    typealias Frame = [String: Any]
    private let instance = "0123456789abcdef0123456789abcdef"

    private func wire(_ frame: Frame) throws -> String {
        String(decoding: try JSONSerialization.data(withJSONObject: frame), as: UTF8.self)
    }

    private func roundTrip(_ frame: Frame) throws {
        let encoded = try HubProtocol.encode(frame)
        let parsed = try HubProtocol.decode(encoded)
        XCTAssertEqual(parsed as NSDictionary, frame as NSDictionary)
        XCTAssertEqual(try JSONSerialization.jsonObject(with: Data(encoded.utf8)) as? NSDictionary, frame as NSDictionary)
    }

    private func rejects(_ frame: Frame, _ expected: HubProtocolError = .invalidFrame) throws {
        XCTAssertThrowsError(try HubProtocol.encode(frame)) { XCTAssertEqual($0 as? HubProtocolError, expected) }
        XCTAssertThrowsError(try HubProtocol.decode(wire(frame))) { XCTAssertEqual($0 as? HubProtocolError, expected) }
    }

    private func fixture(_ version: Int, _ name: String) throws -> [Frame] {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../fixtures/hub-v\(version)/\(name).json")
        let frames = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [Frame])
        XCTAssertFalse(frames.isEmpty)
        return frames
    }

    func testSharedFixtures() throws {
        var kinds = Set<String>()
        for version in [1, 2] {
            let files = version == 1 ? ["hello", "welcome", "request", "response", "snapshot", "event"] : ["hello", "capabilities-changed"]
            for file in files {
                for var frame in try fixture(version, file) {
                    if version == 1 {
                        try rejects(frame, .protocolIncompatible)
                        frame["hubProtocol"] = 2
                    }
                    try roundTrip(frame)
                    kinds.insert(try XCTUnwrap(frame["type"] as? String))
                }
            }
            for entry in try fixture(version, "invalid") {
                var frame = try XCTUnwrap(entry["frame"] as? Frame)
                if version == 1 && entry["case"] as? String == "unsupported_version" {
                    try roundTrip(frame)
                } else if frame["hubProtocol"] as? Int == 1 {
                    try rejects(frame, .protocolIncompatible)
                    if version == 1 {
                        frame["hubProtocol"] = 2
                        try rejects(frame)
                    }
                } else {
                    try rejects(frame)
                }
            }
        }
        XCTAssertEqual(kinds.count, 12)
    }

    func testHandshake() throws {
        let hello: Frame = ["type": "hello", "hubProtocol": 2, "instanceId": instance, "deviceId": "d", "appId": "a", "deviceName": "设备", "appName": "App"]
        try roundTrip(hello)
        var welcome: Frame = ["type": "welcome", "hubProtocol": 2, "instanceId": instance, "generation": 4]
        try roundTrip(welcome)
        welcome["hubProtocol"] = 1
        try rejects(welcome, .protocolIncompatible)
        for key in ["deviceName", "deviceId", "appName", "appId", "instanceId"] {
            try rejects(hello.merging([key: ""]) { $1 })
        }
    }

    func testStrictFieldsAndNestedValues() throws {
        for (file, kind, key, bad) in [
            ("request", "request", "segments", [1] as Any), ("request", "request", "headers", ["x": false]),
            ("response", "response", "status", true), ("event", "subscribe", "eventTypes", [false]),
            ("event", "subscribed", "subscriptionId", ""), ("event", "event", "subscriptionId", ""),
            ("event", "unsubscribe", "generation", 0), ("event", "subscriptionEnd", "reason", "")
        ] as [(String, String, String, Any)] {
            var frame = try XCTUnwrap(try fixture(1, file).first { $0["type"] as? String == kind })
            frame["hubProtocol"] = 2
            frame[key] = bad
            try rejects(frame)
        }
        var frame = try XCTUnwrap(try fixture(1, "snapshot").last)
        frame["hubProtocol"] = 2
        let base: Frame = ["id": "x", "resources": [], "commands": []]
        for patch: Frame in [["id": ""], ["scope": "global"], ["scope": "page"], ["scopeRevision": true],
                             ["description": false], ["commands": [["method": 1, "path": []]]],
                             ["resources": [["method": "GET", "path": [2]]]]] {
            frame["capabilities"] = [base.merging(patch) { $1 }]
            try rejects(frame)
        }
        var nested = try XCTUnwrap(try fixture(1, "event").first { $0["type"] as? String == "event" })
        nested["hubProtocol"] = 2
        nested["payload"] = ["items": [NSNull(), true, 1, 1.25, "/💡"] as [Any]]
        try roundTrip(nested)
        for item: Any in [Date(), Double.infinity, [1: "non-string key"] as [Int: String]] {
            nested["payload"] = ["value": [item]]
            XCTAssertThrowsError(try HubProtocol.encode(nested)) { XCTAssertEqual($0 as? HubProtocolError, .invalidFrame) }
        }
    }

    func testStrictWireSyntaxAndVersionPriority() throws {
        for raw in ["[]", "{}", "{", #"{"hubProtocol":2,}"#, #"{"hubProtocol":1,"k":{"a":0,"\u0061":0}}"#,
                    #"{"hubProtocol":1,"k":"\uD800"}"#, #"{"hubProtocol":1,"\uDC00":0}"#,
                    #"{"hubProtocol":true}"#, #"{"hubProtocol":2.0}"#, #"{"hubProtocol":1e0}"#,
                    #"{"hubProtocol":1,"k":1e999}"#, #"{"hubProtocol":1} false"#] {
            XCTAssertThrowsError(try HubProtocol.decode(raw)) { XCTAssertEqual($0 as? HubProtocolError, .invalidFrame, raw) }
        }
        try rejects(["hubProtocol": -1, "type": false], .protocolIncompatible)
        XCTAssertThrowsError(try HubProtocol.encode(["hubProtocol": 1, "extra": Date()])) {
            XCTAssertEqual($0 as? HubProtocolError, .invalidFrame)
        }
    }

    func testUnicodeKeysAndScalarTypes() throws {
        var frame = try XCTUnwrap(try fixture(1, "request").first)
        frame["hubProtocol"] = 2
        let first = "é" as NSString
        let second = "e\u{301}" as NSString
        let object = NSMutableDictionary()
        object[first] = "one"
        object[second] = "two"
        frame["headers"] = object
        frame["body"] = [object, NSNumber(value: 2.0)] as [Any]
        let encoded = try HubProtocol.encode(frame)
        let decoded = try HubProtocol.decode(encoded)
        for text in [encoded, try HubProtocol.encode(decoded)] {
            let result = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(text.utf8)) as? NSDictionary)
            let headers = try XCTUnwrap(result["headers"] as? NSDictionary)
            XCTAssertEqual(headers.count, 2)
            XCTAssertEqual(headers[first] as? String, "one")
            XCTAssertEqual(headers[second] as? String, "two")
            XCTAssertTrue(text.contains("2.0"))
        }
        object[second] = true
        XCTAssertThrowsError(try HubProtocol.encode(frame))
        XCTAssertThrowsError(try HubProtocol.decode(encoded.replacingOccurrences(of: #""two""#, with: "true")))
        object[second] = "two"
        let invalid = NSString(characters: [0xD800], length: 1)
        for value in [invalid as Any, NSDictionary(object: "bad", forKey: invalid)] {
            frame["body"] = value
            XCTAssertThrowsError(try HubProtocol.encode(frame)) { XCTAssertEqual($0 as? HubProtocolError, .invalidFrame) }
        }
    }

    func testRevisionAndGenerationLimits() throws {
        var snapshot = try XCTUnwrap(try fixture(1, "snapshot").last)
        snapshot["hubProtocol"] = 2
        let changed = try XCTUnwrap(try fixture(2, "capabilities-changed").first)
        for var frame in [snapshot, changed] {
            for valid in [0, 9007199254740991] {
                frame["registryRevision"] = valid
                try roundTrip(frame)
            }
            for invalid: Any in [-1, 0.5, false, 9007199254740992] {
                frame["registryRevision"] = invalid
                try rejects(frame)
            }
        }
        for value: Any in [false, 1.25, -1, 0] {
            try rejects(changed.merging(["generation": value]) { $1 })
        }
        try roundTrip(changed.merging(["generation": 9007199254740992]) { $1 })
        XCTAssertThrowsError(try HubProtocol.encode(changed.merging(["generation": 2.0]) { $1 }))
        let raw = try wire(changed)
        XCTAssertThrowsError(try HubProtocol.decode(raw.replacingOccurrences(of: #""generation":1"#, with: #""generation":1.0"#)))
    }

    func testWireNumberGrammarAndPrecision() throws {
        var frame = try XCTUnwrap(try fixture(1, "response").first)
        frame["hubProtocol"] = 2
        frame["body"] = "TOKEN"
        let template = try wire(frame)
        func decodedBody(_ token: String) throws -> Double {
            let raw = template.replacingOccurrences(of: #""TOKEN""#, with: token)
            let decoded = try HubProtocol.decode(raw)
            return try XCTUnwrap(decoded["body"] as? NSNumber).doubleValue
        }
        for token in ["1\u{0}", "\u{0}1", "\u{feff}2", "+1", ".5", "1.", "01.2", "1e", "1e+", "--1", "1e999"] {
            XCTAssertThrowsError(try decodedBody(token)) { XCTAssertEqual($0 as? HubProtocolError, .invalidFrame) }
        }
        XCTAssertEqual(try decodedBody("-1e-999").bitPattern, (-0.0 as Double).bitPattern)
        let float = Float(1).nextUp
        for expected in [Double(1).nextUp, -0.0, Double.leastNonzeroMagnitude, Double.greatestFiniteMagnitude, Double(float)] {
            frame["body"] = expected == Double(float) ? NSNumber(value: float) : NSNumber(value: expected)
            let decoded = try HubProtocol.decode(HubProtocol.encode(frame))
            XCTAssertEqual(try XCTUnwrap(decoded["body"] as? NSNumber).doubleValue.bitPattern, expected.bitPattern)
        }
        let decimal = "12345678901234567890.123456789"
        frame["body"] = NSDecimalNumber(string: decimal)
        XCTAssertTrue(try HubProtocol.encode(frame).contains(decimal))
    }

    func testUTF8ByteLimit() throws {
        var hello = try XCTUnwrap(try fixture(2, "hello").first)
        hello["appName"] = "灯"
        let overhead = try HubProtocol.encode(hello).utf8.count
        hello["appName"] = "灯" + String(repeating: "x", count: 1048576 - overhead)
        for limit in [overhead - 1, 0, -1] {
            XCTAssertThrowsError(try HubProtocol.encode(hello, maxFrameBytes: limit))
        }
        let atLimit = try HubProtocol.encode(hello)
        XCTAssertEqual(atLimit.utf8.count, 1048576)
        XCTAssertEqual(try HubProtocol.decode(atLimit)["appName"] as? String, hello["appName"] as? String)
        XCTAssertThrowsError(try HubProtocol.decode(atLimit + " "))
        XCTAssertThrowsError(try HubProtocol.decode(atLimit, maxFrameBytes: 1048575))
        XCTAssertNoThrow(try HubProtocol.decode(atLimit + " ", maxFrameBytes: 1048577))
        hello["appName"] = (hello["appName"] as? String ?? "") + "x"
        XCTAssertThrowsError(try HubProtocol.encode(hello))
        XCTAssertEqual(try HubProtocol.encode(hello, maxFrameBytes: 1048577).utf8.count, 1048577)
    }
}
