import XCTest

private typealias Frame = HubProtocol.Frame

private final class Box<Value> {
    private let lock = NSLock()
    private var value: Value
    init(_ value: Value) { self.value = value }
    func withValue<T>(_ body: (inout Value) -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body(&value)
    }
    var copy: Value { withValue { $0 } }
}

private func eventually(_ message: String, _ condition: () -> Bool) throws {
    let deadline = ProcessInfo.processInfo.systemUptime + 10
    while !condition() {
        if ProcessInfo.processInfo.systemUptime >= deadline { throw NSError(domain: message, code: 1) }
        Thread.sleep(forTimeInterval: 0.005)
    }
}

private final class Socket: HubSocket {
    typealias Write = (frame: Frame, finish: (Error?) -> Void)
    let sends = Box<[Write]>([])
    var read: ((Result<String, Error>) -> Void)?
    var onSend: ((Frame) -> Void)?
    var closed = false
    func send(_ text: String, completion: @escaping (Error?) -> Void) {
        let frame = try! HubProtocol.decode(text)
        onSend?(frame)
        sends.withValue { $0.append((frame, completion)) }
    }
    func receive(_ completion: @escaping (Result<String, Error>) -> Void) { read = completion }
    func close() { closed = true }
    var frames: [Frame] { sends.copy.map { $0.frame } }
    func deliver(_ fields: Frame) throws {
        var frame: Frame = ["hubProtocol": 2, "generation": 1, "instanceId": frames[0]["instanceId"]!]
        frame.merge(fields) { _, new in new }
        try XCTUnwrap(read)(.success(try HubProtocol.encode(frame)))
    }
    func response(_ id: String) throws -> Frame {
        func find() -> Frame? { frames.last { $0["requestId"] as? String == id } }
        try eventually("response " + id) { find() != nil }
        return try XCTUnwrap(find())
    }
    func request(_ id: String, _ method: String, _ path: [String], _ headers: [String: String] = [:], _ body: Any = NSNull()) throws {
        try deliver(["type": "request", "requestId": id, "method": method, "segments": path, "headers": headers, "body": body])
    }
    func subscribe(_ id: String, _ types: [String]) throws {
        try deliver(["type": "subscribe", "subscriptionId": id, "eventTypes": types])
    }
    func snapshot(_ id: String = "s") throws {
        try deliver(["type": "snapshot", "requestId": id])
    }
}

private let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent()
private func config(_ port: Int = 1) -> HubTransport.Configuration {
    .init(url: URL(string: "ws://127.0.0.1:\(port)/app")!, deviceId: "test", deviceName: "Darwin",
          appId: "suite", appName: "Dispatcher XCTest")
}
private func declaration(_ id: String = "editor", page: String? = nil) -> Frame {
    var cap: Frame = ["id": id, "resources": [["method": "GET", "path": ["info"]]],
                      "commands": [["method": "POST", "path": ["edit"]], ["method": "POST", "path": ["hold"]]]]
    if let page = page { cap["pageId"] = page; cap["scope"] = "page" }
    return cap
}
private func headers(_ selector: HubRegistry.Selector) -> [String: String] {
    ["X-DCP-Capability-Id": selector.id, "X-DCP-Capability-Scope": "page",
     "X-DCP-Page-Id": selector.pageId!, "X-DCP-Scope-Revision": String(selector.scopeRevision)]
}

private final class Rig {
    let registry = HubRegistry()
    var peers = [Socket]()
    var retries = [() -> Void]()
    let capacity: Int
    let handlerQueue: DispatchQueue
    init(capacity: Int = 64, handlerQueue: DispatchQueue = .global()) {
        self.capacity = capacity
        self.handlerQueue = handlerQueue
    }
    lazy var dispatcher = HubDispatcher(registry: registry, eventCapacity: 2, requestCapacity: capacity, handlerQueue: handlerQueue) { opened, closed, receive in
        HubTransport(configuration: config(), available: { true }, dial: { [unowned self] _ in
            let socket = Socket()
            self.peers.append(socket)
            return socket
        }, retry: { [unowned self] in self.retries.append($0) }, opened: opened, closed: closed, receive: receive)
    }
    func welcome() throws -> Socket {
        try dispatcher.start()
        let peer = try XCTUnwrap(peers.last)
        peer.sends.copy[0].finish(nil)
        try peer.deliver(["type": "welcome"])
        return peer
    }
}

final class HubDispatcherTests: XCTestCase {
    func testRoutesSelectorsLeasesAndReverseCompletions() throws {
        let rig = Rig(capacity: 2)
        defer { rig.dispatcher.stop() }
        let peer = try rig.welcome()
        try peer.snapshot()
        XCTAssertEqual(try peer.response("s")["registryRevision"] as? Int, 0)
        XCTAssertEqual((try peer.response("s")["capabilities"] as? [Frame])?.count, 0)
        let calls = Box<[String]>([])
        let pending = Box<[String: HubRegistry.Reply]>([:])
        func register(_ page: String?) throws -> HubRegistry.Selector {
            try rig.registry.register(declaration(page: page)) { _, frame, finish in
                let id = frame["requestId"] as! String
                calls.withValue { $0.append((page ?? "app") + "/" + id) }
                if id == "throw" { throw URLError(.cancelled) }
                if ["A", "B"].contains(id) {
                    XCTAssertEqual(frame["method"] as? String, "POST")
                    XCTAssertEqual(frame["segments"] as? [String], ["edit"])
                    XCTAssertEqual((frame["body"] as? Frame)?["id"] as? String, id)
                    pending.withValue { $0[id] = finish }
                } else { finish(.success(frame["body"]!)) }
            }
        }
        _ = try register(nil)
        let a = try register("A"), b = try register("B")
        try peer.request("app", "GET", ["info"])
        XCTAssertEqual((try peer.response("app")["body"] as? Frame)?.count, 0)
        try peer.request("invalid", "POST", ["edit"], [:], [])
        try peer.request("method", "GET", ["edit"])
        try peer.request("path", "POST", ["other"], [:], [:])
        for (id, status, code) in [("invalid", 400, "invalid_request"), ("method", 404, "not_found"), ("path", 404, "not_found")] {
            let response = try peer.response(id), body = response["body"] as? Frame
            XCTAssertEqual(response["status"] as? Int, status)
            XCTAssertEqual(body?["ok"] as? Bool, false)
            XCTAssertEqual(body?["code"] as? String, code)
            XCTAssertNotNil(body?["message"] as? String)
        }
        for (id, selector) in [("A", a), ("A", a), ("B", b)] {
            try peer.request(id, "POST", ["edit"], headers(selector), ["id": id])
        }
        try eventually("two handlers holding leases") { pending.copy.count == 2 }
        try peer.request("busy", "GET", ["info"])
        XCTAssertEqual((try peer.response("busy")["body"] as? Frame)?["code"] as? String, "busy")
        let closing = try rig.registry.closeBegin(a)
        XCTAssertFalse(try rig.registry.closeAwait(closing, until: .now()))
        try peer.snapshot("after-close")
        let snap = try peer.response("after-close")
        XCTAssertEqual(snap["registryRevision"] as? Int, 4)
        XCTAssertEqual((snap["capabilities"] as? [Frame])?.compactMap { $0["pageId"] as? String }, ["B"])
        try XCTUnwrap(pending.copy["B"])(.success("second"))
        try peer.request("gone", "POST", ["edit"], headers(a), [:])
        XCTAssertEqual(try peer.response("gone")["status"] as? Int, 410)
        _ = try register("A")
        try peer.request("stale", "POST", ["edit"], headers(a), [:])
        XCTAssertEqual((try peer.response("stale")["body"] as? Frame)?["code"] as? String, "page_capability_gone")
        let finish = try XCTUnwrap(pending.copy["A"])
        finish(.success("first")); finish(.success("duplicate"))
        XCTAssertTrue(try rig.registry.closeAwait(closing, until: .now() + 1))
        let responses = peer.frames.filter { ["A", "B"].contains($0["requestId"] as? String ?? "") }
        XCTAssertEqual(responses.compactMap { $0["requestId"] as? String }, ["B", "A"])
        XCTAssertEqual(responses.compactMap { $0["body"] as? String }, ["second", "first"])
        try peer.request("throw", "POST", ["edit"], headers(b), [:])
        XCTAssertEqual((try peer.response("throw")["body"] as? Frame)?["code"] as? String, "internal_error")
        XCTAssertTrue(try rig.registry.closeAwait(rig.registry.closeBegin(b), until: .now()))
        XCTAssertEqual(calls.copy.sorted(), ["app/app", "A/A", "B/B", "B/throw"].sorted())
    }

    func testSubscriptionRegistrationAckFilteringOverflowAndCleanup() throws {
        let rig = Rig()
        let peer = try rig.welcome()
        defer { rig.dispatcher.stop() }
        XCTAssertEqual(rig.dispatcher.consumerCount, 0)
        peer.onSend = { frame in
            guard frame["type"] as? String == "subscribed", frame["subscriptionId"] as? String == "filtered" else { return }
            XCTAssertEqual(rig.dispatcher.consumerCount, 1)
            rig.dispatcher.publish(["type": "matched", "value": 1])
        }
        try peer.subscribe("filtered", ["matched"])
        try peer.subscribe("filtered", ["matched"])
        rig.dispatcher.publish(["type": "ignored"])
        XCTAssertEqual(peer.frames.compactMap { $0["type"] as? String }, ["hello", "subscribed"])
        peer.sends.copy.last!.finish(nil)
        XCTAssertEqual((peer.frames.last?["payload"] as? Frame)?["value"] as? Int, 1)
        peer.sends.copy.last!.finish(nil)
        try peer.subscribe("all", [])
        peer.sends.copy.last!.finish(nil)
        rig.dispatcher.publish(["type": "other"])
        XCTAssertEqual(peer.frames.last?["subscriptionId"] as? String, "all")
        let paused = peer.sends.copy.last!.finish
        for i in 1...3 { rig.dispatcher.publish(["type": "other", "value": i]) }
        XCTAssertEqual(peer.frames.last?["reason"] as? String, "subscription_overflow")
        XCTAssertEqual(rig.dispatcher.consumerCount, 1)
        let count = peer.frames.count
        paused(nil)
        XCTAssertEqual(peer.frames.count, count)
        try peer.deliver(["type": "unsubscribe", "subscriptionId": "filtered"])
        XCTAssertEqual(peer.frames.last?["reason"] as? String, "cancelled")
        XCTAssertEqual(rig.dispatcher.consumerCount, 0)
        peer.onSend = nil
        try peer.subscribe("dropped", [])
        peer.read?(.failure(URLError(.networkConnectionLost)))
        XCTAssertEqual(rig.dispatcher.consumerCount, 0)
        try XCTUnwrap(rig.retries.first)()
        let next = try rig.welcome()
        rig.dispatcher.publish(["type": "other"])
        XCTAssertEqual(next.frames.count, 1)
        try next.subscribe("stopped", [])
        rig.dispatcher.stop()
        XCTAssertEqual(rig.dispatcher.consumerCount, 0)
    }

    func testSnapshotAndActualWriteBarriersAcrossReusedGeneration() throws {
        let rig = Rig()
        defer { rig.dispatcher.stop() }
        func commit(_ id: String) throws {
            try rig.registry.register(declaration(id)) { _, _, _ in XCTFail("unexpected invocation") }
        }
        try commit("before-install")
        let peer = try rig.welcome()
        let first = try XCTUnwrap(rig.dispatcher.observerConnection)
        try commit("after-install")
        try peer.snapshot("baseline")
        let copied = try peer.response("baseline")
        XCTAssertEqual(copied["registryRevision"] as? Int, 2)
        XCTAssertEqual((copied["capabilities"] as? [Frame])?.count, 2)
        // Commit after the snapshot copy, before its actual write completes.
        try commit("after-copy")
        XCTAssertEqual(peer.frames.count, 2)
        peer.sends.copy.last!.finish(nil)
        let pending = peer.sends.copy.last!
        XCTAssertEqual(pending.frame["registryRevision"] as? Int, 3)
        try commit("during-write")
        XCTAssertEqual(rig.registry.confirmed(first), 0)
        pending.finish(nil)
        XCTAssertEqual(rig.registry.confirmed(first), 3)
        let abandoned = peer.sends.copy.last!
        XCTAssertEqual(abandoned.frame["registryRevision"] as? Int, 4)
        // Fail read while the old write remains outstanding. Reuse generation 1.
        peer.read?(.failure(URLError(.networkConnectionLost)))
        XCTAssertEqual(rig.retries.count, 1)
        rig.retries[0]()
        let next = try rig.welcome()
        let second = try XCTUnwrap(rig.dispatcher.observerConnection)
        XCTAssertFalse(first === second)
        try next.snapshot()
        XCTAssertEqual(try next.response("s")["registryRevision"] as? Int, 4)
        next.sends.copy.last!.finish(nil)
        try commit("new-generation")
        let newWrite = next.sends.copy.last!
        abandoned.finish(nil)
        abandoned.finish(URLError(.cannotWriteToFile))
        XCTAssertNil(rig.registry.confirmed(first))
        XCTAssertEqual(rig.registry.confirmed(second), 0)
        XCTAssertFalse(next.closed)
        XCTAssertEqual(rig.retries.count, 1)
        // Concurrent commit and socket completion must converge in either order.
        let group = DispatchGroup()
        let start = DispatchSemaphore(value: 0)
        DispatchQueue.global().async(group: group) {
            start.wait()
            do { try commit("racing-ack") } catch { XCTFail("commit failed: \(error)") }
        }
        DispatchQueue.global().async(group: group) { start.wait(); newWrite.finish(nil) }
        start.signal(); start.signal()
        XCTAssertEqual(group.wait(timeout: .now() + 3), .success)
        XCTAssertEqual(rig.registry.confirmed(second), 5)
        XCTAssertEqual(next.frames.last?["registryRevision"] as? Int, 6)
        next.sends.copy.last!.finish(nil)
        XCTAssertEqual(rig.registry.confirmed(second), 6)
        try commit("write-error")
        next.sends.copy.last!.finish(URLError(.networkConnectionLost))
        XCTAssertTrue(next.closed)
        XCTAssertNil(rig.registry.confirmed(second))
        XCTAssertEqual(rig.retries.count, 2)
        rig.dispatcher.stop()
        rig.retries[1]()
        XCTAssertEqual(rig.peers.count, 2)
        print("Darwin write barriers generation=1 revisions=2(snapshot),3,4; reused generation=1 revisions=4(snapshot),5,6,7(failed)")
    }

    func testAvailabilityAndEachDialPermitStateReads() throws {
        var client: HubTransport!
        var retries = [() -> Void]()
        var peers = [Socket]()
        func query(_ stage: String) {
            let answered = DispatchSemaphore(value: 0)
            DispatchQueue.global().async { _ = client.state; answered.signal() }
            XCTAssertEqual(answered.wait(timeout: .now() + 1), .success, stage)
        }
        client = HubTransport(configuration: config(), available: { query("availability"); return true },
                              dial: { _ in
                                  query("dial")
                                  let peer = Socket()
                                  peers.append(peer)
                                  return peer
                              }, retry: { retries.append($0) }, receive: { _, _ in })
        defer { client.stop() }
        try client.start()
        peers[0].sends.copy[0].finish(URLError(.cannotConnectToHost))
        try XCTUnwrap(retries.first)()
        XCTAssertEqual(peers.count, 2)
        XCTAssertEqual(peers[1].frames.count, 1)
    }

    func testStopStartWhileDialPendingDiscardsOldPeer() throws {
        let dialing = DispatchSemaphore(value: 0), release = DispatchSemaphore(value: 0)
        let returned = DispatchSemaphore(value: 0), restarted = DispatchSemaphore(value: 0)
        let peers = Box<[Socket]>([])
        let client = HubTransport(configuration: config(), available: { true }, dial: { _ in
            let peer = Socket()
            let index = peers.withValue { $0.append(peer); return $0.count }
            if index == 1 {
                dialing.signal()
                _ = release.wait(timeout: .now() + 5)
            }
            return peer
        }, retry: { _ in XCTFail("stale dial must not schedule retry") }, receive: { _, _ in })
        defer { client.stop() }
        DispatchQueue.global().async {
            defer { returned.signal() }
            do { try client.start() } catch { XCTFail("first start: \(error)") }
        }
        XCTAssertEqual(dialing.wait(timeout: .now() + 2), .success)
        DispatchQueue.global().async {
            defer { restarted.signal() }
            client.stop()
            do { try client.start() } catch { XCTFail("new start: \(error)") }
        }
        let beforeRelease = restarted.wait(timeout: .now() + 1)
        release.signal()
        XCTAssertEqual(beforeRelease, .success, "replacement must start before first dial returns")
        XCTAssertEqual(returned.wait(timeout: .now() + 2), .success)
        if beforeRelease != .success { _ = restarted.wait(timeout: .now() + 2) }
        let old = try XCTUnwrap(peers.copy.first), new = try XCTUnwrap(peers.copy.last)
        XCTAssertTrue(old.closed)
        XCTAssertTrue(old.frames.isEmpty)
        XCTAssertFalse(new.closed)
        new.sends.copy[0].finish(nil)
        try new.deliver(["type": "welcome"])
        XCTAssertEqual(client.state, .connected)
    }

    func testStopDuringInstallReleasesSessionAndRegistryObserver() throws {
        let rig = Rig()
        weak var installing: HubTransport.Connection?
        let prior = try rig.registry.install(generation: 9, wake: { _ in }, close: {
            installing = rig.dispatcher.transport.connection
            XCTAssertNotNil(installing)
            rig.dispatcher.stop()
        })
        let closed = try rig.welcome()
        XCTAssertTrue(closed.closed)
        XCTAssertEqual(rig.dispatcher.transport.state, .stopped)
        XCTAssertNil(rig.registry.confirmed(prior.connection))
        XCTAssertNil(rig.dispatcher.observerConnection)
        // The registry observer's close action strongly references this socket
        // identity. Once both owners retire it, the weak reference must vanish.
        XCTAssertNil(installing)
        let next = try rig.welcome()
        defer { rig.dispatcher.stop() }
        try next.snapshot()
        XCTAssertEqual(try next.response("s")["registryRevision"] as? Int, 0)
        XCTAssertNotNil(rig.dispatcher.observerConnection)
    }

    func testScopeReplacementBetweenRouteResolutionAndLease() throws {
        let handlerQueue = DispatchQueue(label: "test.lease-admission")
        let rig = Rig(handlerQueue: handlerQueue)
        defer { rig.dispatcher.stop() }
        let peer = try rig.welcome()
        let calls = Box<[String]>([])
        let release = DispatchSemaphore(value: 0)
        handlerQueue.async { release.wait() }
        var released = false
        defer { if !released { release.signal() } }
        for page in [nil, "A"] as [String?] {
            let cap = declaration(page: page)
            let id = page ?? "app"
            let original = try rig.registry.register(cap) { _, _, reply in
                calls.withValue { $0.append("original " + id) }
                reply(.success([:]))
            }
            let selector = page == nil ? ["X-DCP-Capability-Id": original.id, "X-DCP-Capability-Scope": "app",
                                          "X-DCP-Scope-Revision": String(original.scopeRevision)] : headers(original)
            // deliver returns after resolve and scheduling, before the held queue can acquire a lease.
            try peer.request(id, "GET", ["info"], selector)
            XCTAssertFalse(peer.frames.contains { $0["requestId"] as? String == id })
            XCTAssertTrue(try rig.registry.closeAwait(rig.registry.closeBegin(original), until: .now()))
            try rig.registry.register(cap) { _, _, reply in
                calls.withValue { $0.append("replacement " + id) }
                reply(.success([:]))
            }
        }
        release.signal()
        released = true
        for (id, status, code, message) in [
            ("app", 409, "capability_scope_expired", "Capability scope mirror expired. Refresh /hello before invoking tools."),
            ("A", 410, "page_capability_gone", "Page capability is no longer available. Refresh /hello before invoking tools.")
        ] {
            let response = try peer.response(id), body = try XCTUnwrap(response["body"] as? Frame)
            XCTAssertEqual(response["status"] as? Int, status)
            XCTAssertEqual(body["ok"] as? Bool, false)
            XCTAssertEqual(body["code"] as? String, code)
            XCTAssertEqual(body["message"] as? String, message)
        }
        XCTAssertEqual(calls.copy, [])
    }

    func testExpiredAppSelectorHasProtocolErrorBody() throws {
        let rig = Rig()
        defer { rig.dispatcher.stop() }
        let app = try rig.registry.register(declaration()) { _, _, _ in XCTFail("stale selector") }
        try rig.registry.closeBegin(app)
        try rig.registry.register(declaration()) { _, _, _ in XCTFail("stale selector routed to replacement") }
        let peer = try rig.welcome()
        try peer.request("expired", "GET", ["info"], ["X-DCP-Capability-Scope": "app",
                         "X-DCP-Capability-Id": app.id, "X-DCP-Scope-Revision": String(app.scopeRevision)])
        let response = try peer.response("expired"), body = try XCTUnwrap(response["body"] as? Frame)
        XCTAssertEqual(response["status"] as? Int, 409)
        XCTAssertEqual(body["ok"] as? Bool, false)
        XCTAssertEqual(body["code"] as? String, "capability_scope_expired")
        XCTAssertEqual(body["message"] as? String, "Capability scope mirror expired. Refresh /hello before invoking tools.")
    }

    func testTransportCompletionCanStopFromAnotherQueue() throws {
        let rig = Rig()
        let peer = try rig.welcome()
        let socket = try XCTUnwrap(rig.dispatcher.transport.connection)
        try rig.dispatcher.transport.send(["type": "capabilitiesChanged", "registryRevision": 0], on: socket) { error in
            XCTAssertNil(error)
            let stopped = DispatchSemaphore(value: 0)
            DispatchQueue.global().async {
                rig.dispatcher.stop()
                stopped.signal()
            }
            XCTAssertEqual(stopped.wait(timeout: .now() + 2), .success)
        }
        peer.sends.copy.last!.finish(nil)
        XCTAssertNil(rig.dispatcher.observerConnection)
        XCTAssertTrue(peer.closed)
    }

    func testLateHandlerCannotWriteToReplacementSocket() throws {
        let rig = Rig()
        defer { rig.dispatcher.stop() }
        let calls = Box<[HubRegistry.Reply]>([])
        try rig.registry.register(declaration()) { _, _, finish in calls.withValue { $0.append(finish) } }
        let peer = try rig.welcome()
        try peer.request("in-flight", "POST", ["edit"], [:], [:])
        try eventually("host started") { calls.copy.count == 1 }
        peer.read?(.failure(URLError(.networkConnectionLost)))
        rig.retries[0]()
        let replacement = try rig.welcome()
        calls.copy[0](.success(["late": true]))
        try replacement.snapshot()
        XCTAssertEqual(replacement.frames.compactMap { $0["type"] as? String }, ["hello", "snapshotResult"])
        XCTAssertEqual(peer.frames.count, 1)
        XCTAssertEqual(calls.copy.count, 1)
    }

    func testRejectedEnvelopesNeverReachRegisteredHandler() throws {
        func fixture(_ path: String) throws -> [Frame] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: root.appendingPathComponent("fixtures/" + path))) as? [Frame])
        }
        let v1 = try fixture("hub-v1/request.json")[0]
        let invalid = try fixture("hub-v2/invalid.json").first { $0["case"] as? String == "negative_registry_revision" }!["frame"] as! Frame
        let outbound = try fixture("hub-v2/capabilities-changed.json")[0]
        for (fields, expected) in [(v1, HubTransport.State.incompatible), (invalid, .retrying), (outbound, .retrying),
                                   (["type": "snapshot", "generation": 2, "requestId": "wrong-gen"], .retrying),
                                   (["type": "snapshot", "instanceId": String(repeating: "0", count: 32), "requestId": "wrong-peer"], .retrying),
                                   ([:], .retrying)] {
            let rig = Rig()
            try rig.registry.register(declaration()) { _, _, _ in XCTFail("invalid request invoked host") }
            let peer = try rig.welcome()
            var frame: Frame = ["hubProtocol": 2, "generation": 1, "instanceId": peer.frames[0]["instanceId"]!]
            frame.merge(fields) { _, new in new }
            if fields["hubProtocol"] != nil { frame["instanceId"] = peer.frames[0]["instanceId"] }
            let text = fields.isEmpty ? "{" : String(decoding: try JSONSerialization.data(withJSONObject: frame), as: UTF8.self)
            peer.read?(.success(text))
            XCTAssertEqual(rig.dispatcher.transport.state, expected)
            XCTAssertTrue(peer.closed)
            XCTAssertEqual(peer.frames.count, 1)
            rig.dispatcher.stop()
        }
        let rig = Rig()
        defer { rig.dispatcher.stop() }
        let peer = try rig.welcome()
        var valid = try fixture("hub-v1/snapshot.json")[0]
        valid["hubProtocol"] = 2
        valid["instanceId"] = peer.frames[0]["instanceId"]
        try peer.deliver(valid)
        XCTAssertEqual(try peer.response("snapshot-1")["type"] as? String, "snapshotResult")
    }
}

extension HubDispatcherTests {
    func testFoundationSocketWithProductionHub() throws {
        let directory = URL(fileURLWithPath: try XCTUnwrap(ProcessInfo.processInfo.environment["R010_RUN_DIR"]))
        let log = directory.appendingPathComponent("peer.log")
        XCTAssertTrue(FileManager.default.createFile(atPath: log.path, contents: nil))
        let output = try FileHandle(forWritingTo: log)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/bash")
        process.arguments = [root.appendingPathComponent(".dev-flow/R010/test-overrides/R010-BF031/unit-backend.sh").path,
                             "--peer", directory.path]
        process.standardOutput = output
        process.standardError = output
        try process.run()
        defer {
            if process.isRunning { process.terminate() }
            process.waitUntilExit()
            output.closeFile()
        }
        func record(_ name: String) throws -> Frame {
            let file = directory.appendingPathComponent(name)
            try eventually("Python HubServer " + name + ", see " + log.path) {
                !process.isRunning || FileManager.default.fileExists(atPath: file.path)
            }
            return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? Frame)
        }
        func signal(_ name: String) throws { try Data().write(to: directory.appendingPathComponent(name)) }
        let port = try XCTUnwrap(record("ready")["port"] as? Int)
        let registry = HubRegistry()
        let calls = Box<[String]>([])
        let held = Box<[String: HubRegistry.Reply]>([:])
        try registry.register(declaration()) { _, frame, finish in
            let id = frame["requestId"] as! String
            calls.withValue { $0.append(id) }
            if let reason = (frame["body"] as? Frame)?["case"] as? String {
                held.withValue { $0[reason] = finish }
                if reason == "connection_lost" { try signal("holding-lost") }
            } else { finish(.success(["origin": "app"])) }
        }
        try registry.register(declaration(page: "A")) { _, frame, finish in
            calls.withValue { $0.append(frame["requestId"] as! String) }
            finish(.success(frame["body"]!))
        }
        let dispatcher = HubDispatcher(registry: registry, configuration: config(port))
        defer { dispatcher.stop() }
        try dispatcher.start()
        let initial = try record("initial"), app = try record("app"), page = try record("page")
        let identity = try XCTUnwrap(initial["instanceId"] as? String)
        XCTAssertEqual(initial["registryRevision"] as? Int, 2)
        XCTAssertEqual(calls.copy, [try XCTUnwrap(app["requestId"] as? String), try XCTUnwrap(page["requestId"] as? String)])
        try eventually("native consumer installed") { dispatcher.consumerCount == 1 }
        dispatcher.publish(["type": "wrong"])
        dispatcher.publish(["type": "change", "value": 23])
        _ = try record("subscribed-events")
        try eventually("unsubscribe released native consumer") { dispatcher.consumerCount == 0 }
        try registry.register(declaration("added")) { _, _, _ in XCTFail("unexpected invocation") }
        let change = try record("change")
        XCTAssertEqual(change["result"] as? String, "applied")
        XCTAssertEqual(change["instance"] as? String, identity)
        XCTAssertEqual(change["revision"] as? Int, 3)
        XCTAssertEqual(change["generation"] as? Int, 1)
        XCTAssertEqual(try record("updated")["registryRevision"] as? Int, 3)
        XCTAssertEqual(try record("request_timeout")["code"] as? String, "request_timeout")
        XCTAssertEqual(try record("connection_lost")["code"] as? String, "connection_lost")
        let recovered = try record("recovered")
        XCTAssertEqual(recovered["instanceId"] as? String, identity)
        XCTAssertEqual(recovered["generation"] as? Int, 2)
        let old = held.copy
        XCTAssertEqual(Set(old.keys), ["request_timeout", "connection_lost"])
        old.values.forEach { $0(.success(["late": true])) }
        try signal("finish")
        _ = try record("done")
        try eventually("Python peer exit") { !process.isRunning }
        XCTAssertEqual(process.terminationStatus, 0)
        XCTAssertEqual(calls.copy.count, 4)
        XCTAssertEqual(Set(calls.copy).count, 4)
        print("Darwin live instance=\(identity) generations=1,2 revisions=2,3 native requestIds=\(calls.copy)")
    }
}
