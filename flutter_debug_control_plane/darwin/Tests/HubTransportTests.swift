import XCTest

private let constructionConfiguration = HubTransport.Configuration(url: URL(string: "ws://127.0.0.1:1/app")!,
    deviceId: "darwin", deviceName: "Darwin", appId: "suite", appName: "Suite")

// The shared BF018 smoke uses a zero-argument constructor in its test bundle.
extension HubTransport {
    convenience init() {
        self.init(configuration: constructionConfiguration) { _, _ in }
    }
}

private final class TestSocket: HubSocket {
    var writes: [HubProtocol.Frame] = []
    var sent: [(Error?) -> Void] = []
    var read: ((Result<String, Error>) -> Void)?
    private(set) var readCount = 0
    var closed = false
    func send(_ text: String, completion: @escaping (Error?) -> Void) {
        writes.append(try! HubProtocol.decode(text))
        sent.append(completion)
    }
    func receive(_ completion: @escaping (Result<String, Error>) -> Void) {
        readCount += 1
        read = completion
    }
    func close() { closed = true }
}

final class HubTransportTests: XCTestCase {
    private var sockets: [TestSocket] = []
    private var retries: [() -> Void] = []

    private func transport(available: Bool = true,
                           receive: @escaping HubTransport.Receiver = { _, _ in }) -> HubTransport {
        HubTransport(configuration: constructionConfiguration, available: { available }, dial: { _ in
            let socket = TestSocket()
            self.sockets.append(socket)
            return socket
        }, retry: { self.retries.append($0) }, receive: receive)
    }

    private func welcome(_ socket: TestSocket, _ generation: Int) throws {
        let hello = try XCTUnwrap(socket.writes.first)
        XCTAssertEqual(hello["deviceId"] as? String, "darwin")
        XCTAssertEqual(hello["appId"] as? String, "suite")
        socket.sent[0](nil)
        let frame: HubProtocol.Frame = ["type": "welcome", "instanceId": hello["instanceId"]!,
                                        "generation": generation, "hubProtocol": 2]
        try XCTUnwrap(socket.read)(.success(try HubProtocol.encode(frame)))
    }

    func testUnavailableAndStoppedRetry() throws {
        let old = transport(available: false)
        XCTAssertThrowsError(try old.start()) { XCTAssertEqual($0 as? HubTransport.Failure, .unsupportedPlatform) }
        XCTAssertTrue(sockets.isEmpty && retries.isEmpty)
        let client = transport()
        XCTAssertTrue(sockets.isEmpty)
        try client.start()
        XCTAssertNil(client.connection)
        sockets[0].sent[0](URLError(.cannotConnectToHost))
        XCTAssertEqual(client.state, .retrying)
        let retry = try XCTUnwrap(retries.first)
        client.stop()
        retry()
        XCTAssertEqual(client.state, .stopped)
        XCTAssertEqual(sockets.count, 1)
        try client.start()
        XCTAssertEqual(sockets.count, 2)
        client.stop()
    }

    func testStaleCallbacksUnknownDeliveryAndRecovery() throws {
        var frames: [String] = []
        let client = transport { frame, _ in frames.append(frame["requestId"] as! String) }
        try client.start()
        try welcome(sockets[0], 1)
        let first = try XCTUnwrap(client.connection)
        let id = try XCTUnwrap(sockets[0].writes[0]["instanceId"] as? String)
        func snapshot(_ generation: Int, _ requestId: String) throws -> String {
            try HubProtocol.encode(["type": "snapshot", "hubProtocol": 2, "instanceId": id,
                                    "generation": generation, "requestId": requestId])
        }
        let oldRead = try XCTUnwrap(sockets[0].read)
        try oldRead(.success(snapshot(1, "one")))
        let result: HubProtocol.Frame = ["type": "snapshotResult", "requestId": "one",
                                         "registryRevision": 0, "capabilities": []]
        try client.send(result, on: first)
        let oldWrite = try XCTUnwrap(sockets[0].sent.last)
        oldWrite(URLError(.networkConnectionLost))
        XCTAssertTrue(sockets[0].closed)
        let queued = try XCTUnwrap(retries.first)
        queued()
        try welcome(sockets[1], 2)
        XCTAssertEqual(sockets[1].writes[0]["instanceId"] as? String, id)
        try oldRead(.success(snapshot(1, "one")))
        oldWrite(nil)
        oldWrite(URLError(.networkConnectionLost))
        queued()
        XCTAssertThrowsError(try client.send(result, on: first))
        XCTAssertEqual(sockets.count, 2)
        XCTAssertEqual(sockets[1].writes.count, 1)
        XCTAssertEqual(frames, ["one"])
        XCTAssertEqual(client.state, .connected)
        let currentRead = try XCTUnwrap(sockets[1].read)
        try currentRead(.success(snapshot(2, "two")))
        XCTAssertEqual(frames, ["one", "two"])
        var second = result
        second["requestId"] = "two"
        try client.send(second, on: XCTUnwrap(client.connection))
        XCTAssertEqual(sockets[1].writes.last?["generation"] as? Int, 2)
        client.stop()
        client.stop()
        XCTAssertTrue(sockets[1].closed)
        try client.start()
        try currentRead(.success(snapshot(2, "two")))
        XCTAssertEqual(frames, ["one", "two"])
        client.stop()
    }

    func testStopWhileReceiverWaitsForAnotherQueue() throws {
        let stopped = DispatchSemaphore(value: 0)
        var client: HubTransport!
        client = transport { _, handle in
            let active = client!
            DispatchQueue.global().async {
                active.stop()
                stopped.signal()
            }
            guard stopped.wait(timeout: .now() + 2) == .success else {
                return XCTFail("stop waited for the host receiver to return")
            }
            do {
                try active.send(["type": "capabilitiesChanged", "registryRevision": 0], on: handle)
                XCTFail("stopped connection accepted a result")
            } catch {
                XCTAssertEqual(error as? HubTransport.Failure, .staleConnection)
            }
        }
        defer { client.stop(); client = nil }
        try client.start()
        let socket = try XCTUnwrap(sockets.first)
        try welcome(socket, 1)
        let reads = socket.readCount
        let id = try XCTUnwrap(socket.writes.first?["instanceId"])
        let frame = try HubProtocol.encode(["type": "snapshot", "instanceId": id,
                                            "hubProtocol": 2, "generation": 1, "requestId": "stop"])
        try XCTUnwrap(socket.read)(.success(frame))
        XCTAssertTrue(socket.closed)
        XCTAssertEqual(client.state, .stopped)
        XCTAssertEqual(socket.readCount, reads)
        XCTAssertEqual(socket.writes.count, 1)
    }

    func testWideGenerationAndMismatchedFrame() throws {
        var delivered = 0
        let client = transport { _, _ in delivered += 1 }
        try client.start()
        let socket = try XCTUnwrap(sockets.first)
        socket.sent[0](nil)
        let id = try XCTUnwrap(socket.writes[0]["instanceId"] as? String)
        let generation = "18446744073709551616001"
        func frame(_ type: String, generation: String, extra: String = "") -> String {
            #"{"hubProtocol":2,"instanceId":"\#(id)","type":"\#(type)","generation":\#(generation)\#(extra)}"#
        }
        try XCTUnwrap(socket.read)(.success(frame("welcome", generation: generation)))
        XCTAssertNotNil(client.connection)
        let extra = #","requestId":"wide""#
        try XCTUnwrap(socket.read)(.success(frame("snapshot", generation: generation, extra: extra)))
        XCTAssertEqual(delivered, 1)
        try XCTUnwrap(socket.read)(.success(frame("snapshot", generation: "18446744073709551616002", extra: extra)))
        XCTAssertEqual(delivered, 1)
        XCTAssertEqual(client.state, .retrying)
        client.stop()
    }

    func testInvalidHandshakeAndIncompatibleVersion() throws {
        let client = transport()
        try client.start()
        sockets[0].sent[0](nil)
        var welcome: HubProtocol.Frame = ["type": "welcome", "generation": 1, "hubProtocol": 2,
                                           "instanceId": String(repeating: "0", count: 32)]
        try XCTUnwrap(sockets[0].read)(.success(try HubProtocol.encode(welcome)))
        XCTAssertNil(client.connection)
        try XCTUnwrap(retries.first)()
        sockets[1].sent[0](nil)
        welcome["instanceId"] = sockets[1].writes[0]["instanceId"]
        let v1 = try HubProtocol.encode(welcome).replacingOccurrences(of: #""hubProtocol":2"#,
                                                                      with: #""hubProtocol":1"#)
        try XCTUnwrap(sockets[1].read)(.success(v1))
        XCTAssertEqual(client.state, .incompatible)
        XCTAssertEqual(retries.count, 1)
        client.stop()
    }
}

private final class LocalHub {
    private let process = Process()
    private let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)

    init(version: Int) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        process.executableURL = URL(fileURLWithPath: "/bin/bash")
        process.arguments = [root.appendingPathComponent(".dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh").path,
                             "--peer", directory.path, String(version)]
        do {
            try process.run()
        } catch {
            try? FileManager.default.removeItem(at: directory)
            throw error
        }
    }

    func signal(_ name: String) throws {
        try Data().write(to: directory.appendingPathComponent(name))
    }

    func record(_ name: String) throws -> HubProtocol.Frame {
        let url = directory.appendingPathComponent(name)
        let limit = ProcessInfo.processInfo.systemUptime + 8
        while process.isRunning && ProcessInfo.processInfo.systemUptime < limit {
            if let data = try? Data(contentsOf: url) {
                return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? HubProtocol.Frame)
            }
            Thread.sleep(forTimeInterval: 0.02)
        }
        throw NSError(domain: "Missing Hub observation: " + name, code: 1)
    }

    func stop() {
        try? signal("done")
        let limit = ProcessInfo.processInfo.systemUptime + 2
        while process.isRunning && ProcessInfo.processInfo.systemUptime < limit { Thread.sleep(forTimeInterval: 0.02) }
        if process.isRunning { process.terminate() }
        process.waitUntilExit()
        try? FileManager.default.removeItem(at: directory)
    }
}

extension HubTransportTests {
    private func liveConfiguration(_ hub: LocalHub) throws -> HubTransport.Configuration {
        let port = try XCTUnwrap(hub.record("ready")["port"] as? Int)
        return .init(url: URL(string: "ws://127.0.0.1:\(port)/app")!,
                     deviceId: "darwin", deviceName: "Darwin", appId: "suite", appName: "Suite")
    }

    func testProductionHubSnapshotQuietDisconnectAndStop() throws {
        let hub = try LocalHub(version: 2)
        defer { hub.stop() }
        var client: HubTransport!
        var received: [Int: String] = [:]
        let seen = NSLock()
        client = HubTransport(configuration: try liveConfiguration(hub)) { frame, session in
            do {
                let generation = try XCTUnwrap(session.generation as? Int)
                let requestId = try XCTUnwrap(frame["requestId"] as? String)
                XCTAssertEqual(frame["type"] as? String, "snapshot")
                print("Darwin received snapshot", frame)
                seen.lock()
                received[generation] = requestId
                seen.unlock()
                try client.send(["type": "snapshotResult", "requestId": requestId, "capabilities": [],
                                 "registryRevision": 7], on: session)
            } catch { XCTFail("snapshot failure: \(error)") }
        }
        defer { client.stop(); client = nil }
        try client.start()
        var identities: [String] = []
        for generation in 1...2 {
            let hello = try hub.record("hello-\(generation)")
            let result = try hub.record("result-\(generation)")
            identities.append(try XCTUnwrap(hello["instanceId"] as? String))
            XCTAssertEqual(hello["deviceId"] as? String, "darwin")
            XCTAssertEqual(hello["appId"] as? String, "suite")
            XCTAssertEqual(result["generation"] as? Int, generation)
            XCTAssertEqual(result["instanceId"] as? String, identities.last)
            seen.lock()
            let requestId = received[generation]
            seen.unlock()
            XCTAssertNotNil(requestId)
            XCTAssertEqual(result["requestId"] as? String, requestId)
            XCTAssertEqual(result["registryRevision"] as? Int, 7)
            XCTAssertEqual((result["capabilities"] as? [Any])?.count, 0)
            if generation == 1 { try hub.signal("drop") }
        }
        XCTAssertEqual(identities.first, identities.last)
        let stopped = expectation(description: "stop during pending receive")
        DispatchQueue.global().async { client.stop(); stopped.fulfill() }
        wait(for: [stopped], timeout: 2)
        _ = try hub.record("closed-2")
        XCTAssertEqual(client.state, .stopped)
    }

    func testProductionHubVersionRejection() throws {
        let hub = try LocalHub(version: 1)
        defer { hub.stop() }
        let client = HubTransport(configuration: try liveConfiguration(hub)) { _, _ in XCTFail("rejected handshake") }
        defer { client.stop() }
        try client.start()
        XCTAssertEqual(try hub.record("rejected")["count"] as? Int, 1)
        let limit = ProcessInfo.processInfo.systemUptime + 2
        while client.state != .incompatible && ProcessInfo.processInfo.systemUptime < limit {
            Thread.sleep(forTimeInterval: 0.02)
        }
        XCTAssertEqual(client.state, .incompatible)
    }
}
