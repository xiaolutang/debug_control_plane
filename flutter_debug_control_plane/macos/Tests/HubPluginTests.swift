import FlutterMacOS
import XCTest

private typealias Frame = [String: Any]

private final class Messenger: NSObject, FlutterBinaryMessenger {
    let codec = FlutterStandardMethodCodec.sharedInstance()
    var handler: FlutterBinaryMessageHandler?
    var outbound = [(FlutterMethodCall, FlutterBinaryReply?)]()
    func send(onChannel channel: String, message: Data?) {
        send(onChannel: channel, message: message, binaryReply: nil)
    }
    func send(onChannel channel: String, message: Data?, binaryReply callback: FlutterBinaryReply?) {
        XCTAssertTrue(Thread.isMainThread)
        XCTAssertEqual(channel, "debug_control_plane/method")
        outbound.append((codec.decodeMethodCall(message!), callback))
    }
    func setMessageHandlerOnChannel(_ channel: String, binaryMessageHandler handler: FlutterBinaryMessageHandler?)
        -> FlutterBinaryMessengerConnection
    {
        XCTAssertEqual(channel, "debug_control_plane/method")
        self.handler = handler
        return 1
    }
    func cleanUpConnection(_ connection: FlutterBinaryMessengerConnection) { handler = nil }
    func call(_ method: String, _ args: Frame?, _ completion: @escaping (Any?) -> Void) {
        let data = codec.encode(FlutterMethodCall(methodName: method, arguments: args))
        handler!(data) { bytes in
            guard let bytes else {
                completion(FlutterMethodNotImplemented)
                return
            }
            completion(self.codec.decodeEnvelope(bytes))
        }
    }
}

private final class Registrar: NSObject, FlutterPluginRegistrar, FlutterPluginRegistry {
    let bus = Messenger()
    static let key = "DebugControlPlaneFlutterPlugin"
    var published: NSObject?
    var plugin: DebugControlPlaneFlutterPlugin {
        valuePublished(byPlugin: Self.key) as! DebugControlPlaneFlutterPlugin
    }
    var view: NSView? { nil }
    var viewController: NSViewController? { nil }
    var messenger: FlutterBinaryMessenger { bus }
    var textures: FlutterTextureRegistry { fatalError() }
    func publish(_ value: NSObject) { published = value }
    func register(_ factory: FlutterPlatformViewFactory, withId factoryId: String) { fatalError() }
    func addMethodCallDelegate(_ delegate: FlutterPlugin, channel: FlutterMethodChannel) { fatalError() }
    func addApplicationDelegate(_ delegate: FlutterAppLifecycleDelegate) { fatalError() }
    func lookupKey(forAsset asset: String) -> String { asset }
    func lookupKey(forAsset asset: String, fromPackage package: String) -> String { asset }
    func registrar(forPlugin pluginKey: String) -> FlutterPluginRegistrar {
        XCTAssertEqual(pluginKey, Self.key)
        return self
    }
    func valuePublished(byPlugin pluginKey: String) -> NSObject? {
        pluginKey == Self.key ? published : nil
    }

    override init() {
        super.init()
        DebugControlPlaneFlutterPlugin.register(with: registrar(forPlugin: Self.key))
    }

    func call(_ method: String, _ args: Frame? = nil) -> Any? {
        var received = false
        var result: Any?
        bus.call(method, args) {
            received = true
            result = $0
        }
        XCTAssertTrue(spin { received })
        return result
    }
    var epoch: Int { (call("engine.describe") as! Frame)["engineEpoch"] as! Int }
    func start(_ id: String, device: String = "local") -> Any? {
        call("plane.startHub", config(id, device: device))
    }
    func config(_ id: String, device: String = "local") -> Frame {
        [
            "operationId": id, "engineEpoch": epoch, "hubUrl": "ws://127.0.0.1:1/app",
            "deviceId": device, "deviceName": "Simulator", "appId": "test", "appName": "Tests",
        ]
    }
    func declaration(_ id: String, page: String) -> Frame {
        [
            "engineEpoch": epoch, "capId": "editor", "scope": "page", "pageId": page, "registrationId": id,
            "eventToken": id,
            "commands": [["method": "POST", "path": ["noop"]], ["method": "POST", "path": ["items", "{item}"]]],
            "resources": [["method": "GET", "path": ["items", "{item}"]]],
        ]
    }
    var invokes: [Frame] {
        bus.outbound.filter { $0.0.method == "capability.invoke" }.map { $0.0.arguments as! Frame }
    }
    func finish(_ call: Frame, _ result: Frame = ["result": ["ok": true]]) -> Any? {
        self.call("capability.invoke.result", call.merging(result) { _, new in new })
    }
}

private final class Peer: HubSocket {
    private let lock = NSLock()
    private var writes = [Frame]()
    var read: ((Result<String, Error>) -> Void)?
    private(set) var stops = 0
    var frames: [Frame] {
        lock.lock()
        defer { lock.unlock() }
        return writes
    }
    func send(_ text: String, completion: @escaping (Error?) -> Void) {
        let frame = try! HubProtocol.decode(text)
        lock.lock()
        writes.append(frame)
        lock.unlock()
        completion(nil)
    }
    func close() { stops += 1 }
    func receive(_ completion: @escaping (Result<String, Error>) -> Void) { read = completion }
    func deliver(_ fields: Frame) throws {
        let frame = fields.merging([
            "hubProtocol": 2, "instanceId": try XCTUnwrap(frames.first?["instanceId"]), "generation": 1,
        ]) { x, _ in x }
        try XCTUnwrap(read)(.success(try HubProtocol.encode(frame)))
    }
    func request(_ id: String, _ page: String, revision: Int, method: String = "POST") throws {
        try deliver([
            "type": "request", "requestId": id, "method": method, "segments": ["items", "42"],
            "headers": [
                "x-dcp-capability-id": "editor", "x-dcp-capability-scope": "page", "x-dcp-page-id": page,
                "x-dcp-scope-revision": String(revision),
            ], "body": ["qty": 7],
        ])
    }
    func responses(_ id: String) -> [Frame] {
        frames.filter { $0["type"] as? String == "response" && $0["requestId"] as? String == id }
    }
}

private final class Rig {
    let peer = Peer()
    let registry = HubRegistry()
    var builds = 0
    var fail = false
    lazy var factory: FlutterHubOwner.Factory = { [unowned self] registry, config in
        self.builds += 1
        return HubDispatcher(registry: registry) { opened, closed, receive in
            HubTransport(
                configuration: config, available: { !self.fail }, dial: { _ in self.peer }, retry: { _ in },
                opened: opened, closed: closed, receive: receive)
        }
    }
    init(timeout: TimeInterval = 30) {
        FlutterHubOwner.shared = FlutterHubOwner(registry: registry, invocationTimeout: timeout, factory: factory)
    }
}

private func spin(_ seconds: Double = 2, _ ready: () -> Bool) -> Bool {
    let deadline = Date().addingTimeInterval(seconds)
    while !ready(), Date() < deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.002)) }
    return ready()
}

final class HubPluginTests: XCTestCase {
    override func tearDown() {
        FlutterHubOwner.shared = FlutterHubOwner()
        super.tearDown()
    }

    func testEpochRegistrationResolutionAndEvents() throws {
        let rig = Rig()
        let a = Registrar()
        let b = Registrar()
        XCTAssertNotEqual(a.epoch, b.epoch)
        let original = a.declaration("r", page: "A")
        func register(_ args: Frame) -> Any? { a.call("capability.register", args) }
        let first = try XCTUnwrap(register(original) as? Frame)
        XCTAssertEqual(first["status"] as? String, "committed")
        XCTAssertEqual((register(original) as? Frame)?["scopeRevision"] as? Int, 1)
        XCTAssertEqual(rig.registry.snapshot().revision, 1)
        XCTAssertEqual(rig.builds, 0)
        func changed(_ values: Frame) -> Frame { original.merging(values) { _, new in new } }
        XCTAssertEqual((register(changed(["pageId": "B"])) as? FlutterError)?.code, "registration_conflict")
        XCTAssertEqual(
            (register(changed(["registrationId": "other", "eventToken": "other"])) as? FlutterError)?.code, "duplicate")
        XCTAssertEqual((register(changed(["engineEpoch": b.epoch])) as? FlutterError)?.code, "stale_engine_epoch")
        XCTAssertEqual((register(changed(["resources": false])) as? FlutterError)?.code, "invalid_arguments")
        XCTAssertTrue((a.call("unrecognized") as AnyObject?) === FlutterMethodNotImplemented)
        let resolve = { (id: String) in
            a.call("capability.resolveOrAbort", ["engineEpoch": a.epoch, "registrationId": id]) as? Frame
        }
        XCTAssertEqual(resolve("r")?["status"] as? String, "committed")
        XCTAssertEqual(resolve("late")?["status"] as? String, "aborted")
        XCTAssertEqual((register(changed(["registrationId": "late"])) as? FlutterError)?.code, "registration_aborted")
        for n in 0..<1022 { _ = resolve("aborted-\(n)") }
        XCTAssertEqual(resolve("overflow")?["status"] as? String, "indeterminate")
        let event: Frame = ["type": "changed", "payload": ["value": 1]]
        XCTAssertEqual(
            (a.call("events.emit", changed(["eventToken": "old", "event": event])) as? FlutterError)?.code,
            "stale_event_token")
        XCTAssertNil(a.call("events.emit", changed(["event": event])))
        XCTAssertEqual((a.start("op") as? Frame)?["engineEpoch"] as? Int, a.epoch)
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch": a.epoch, "operationId": "op"]))
        XCTAssertEqual((a.start("again") as? Frame)?["engineEpoch"] as? Int, a.epoch)
        XCTAssertEqual(
            (a.call("plane.hubState", ["engineEpoch": a.epoch, "operationId": "op"]) as? FlutterError)?.code,
            "stale_operation")
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch": a.epoch, "operationId": "again"]))
        XCTAssertEqual(rig.peer.stops, 2)
    }

    func testSharedOwnerAndServiceLifecycle() throws {
        let rig = Rig()
        let a = Registrar()
        let b = Registrar()
        rig.fail = true
        for r in [a, b] { XCTAssertEqual((r.start("failed") as? FlutterError)?.code, "hub_start_failed") }
        rig.fail = false
        XCTAssertEqual((a.start("a") as? Frame)?["phase"] as? String, "awaiting_welcome")
        XCTAssertEqual((a.start("dup") as? FlutterError)?.code, "hub_already_started")
        XCTAssertEqual((b.start("wrong", device: "other") as? FlutterError)?.code, "hub_config_conflict")
        XCTAssertEqual((b.start("b") as? Frame)?["operationId"] as? String, "b")
        XCTAssertEqual(rig.builds, 3)
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["operationId"] as? String == "a" } })
        try rig.peer.deliver(["type": "welcome"])
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["generation"] as? Int == 1 } })
        a.plugin.beginDetach()
        XCTAssertEqual(rig.peer.stops, 0)
        XCTAssertNil(b.call("plane.stopHub", ["engineEpoch": b.epoch, "operationId": "b"]))
        XCTAssertEqual(rig.peer.stops, 1)

        FlutterHubOwner.shared = FlutterHubOwner(registry: rig.registry, serviceOwned: true)
        let denied = Registrar()
        XCTAssertEqual((denied.start("s") as? FlutterError)?.code, "hub_service_ownership_required")
        let config = HubTransport.Configuration(
            url: URL(string: "ws://127.0.0.1:1/app")!, deviceId: "local", deviceName: "Simulator", appId: "test",
            appName: "Tests")
        let service = try rig.factory(rig.registry, config)
        try service.start()
        FlutterHubOwner.shared = FlutterHubOwner(
            registry: rig.registry, serviceOwned: true, serviceDispatcher: service, configuration: config)
        let joined = Registrar()
        XCTAssertNotNil(joined.start("s") as? Frame)
        joined.plugin.beginDetach()
        XCTAssertEqual(rig.peer.stops, 1)
        service.stop()
        XCTAssertEqual(rig.peer.stops, 2)
    }

    func testLateWelcomeCannotReviveSupersededOperation() throws {
        let rig = Rig()
        let a = Registrar()
        let epoch = a.epoch
        _ = a.start("old")
        let oldRead = try XCTUnwrap(rig.peer.read)
        let hello = try XCTUnwrap(rig.peer.frames.first)
        let late = try HubProtocol.encode([
            "type": "welcome", "instanceId": hello["instanceId"]!, "hubProtocol": 2, "generation": 20,
        ])
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch": epoch, "operationId": "old"]))
        _ = a.start("new")
        oldRead(.success(late))
        let args: Frame = ["engineEpoch": epoch, "operationId": "new"]
        let state = a.call("plane.hubState", args) as? Frame
        XCTAssertEqual(state?["phase"] as? String, "awaiting_welcome")
        XCTAssertNil(state?["generation"])
        try rig.peer.deliver(["type": "welcome"])
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["generation"] as? Int == 1 } })
        oldRead(.success(late))
        XCTAssertEqual((a.call("plane.hubState", args) as? Frame)?["generation"] as? Int, 1)
        XCTAssertEqual(
            (a.call("plane.stopHub", ["engineEpoch": epoch, "operationId": "old"]) as? FlutterError)?.code,
            "stale_operation")
        let retiredHandle = a.plugin
        retiredHandle.beginDetach()
        let replacement = Registrar()
        let replacementEpoch = replacement.epoch
        XCTAssertNotEqual(replacementEpoch, epoch)
        _ = replacement.start("new")
        oldRead(.success(late))
        try rig.peer.deliver(["type": "welcome", "generation": 4])
        func events(_ registrar: Registrar) -> [Frame] {
            registrar.bus.outbound.filter { $0.0.method == "plane.hubStateChanged" }.compactMap {
                $0.0.arguments as? Frame
            }
        }
        XCTAssertTrue(spin { events(replacement).contains { $0["generation"] as? Int == 4 } })
        XCTAssertTrue(
            events(replacement).allSatisfy {
                $0["engineEpoch"] as? Int == replacementEpoch && $0["operationId"] as? String == "new"
            })
        XCTAssertFalse(events(replacement).contains { $0["generation"] as? Int == 20 })
        XCTAssertFalse(events(a).contains { $0["generation"] as? Int == 4 })
        replacement.plugin.beginDetach()
    }

    func testDispatcherFailureAndNativeCompletion() throws {
        let rig = Rig()
        let a = Registrar()
        let registration = a.declaration("r", page: "A")
        _ = a.call("capability.register", registration)
        _ = a.start("a")
        defer { a.plugin.beginDetach() }
        try rig.peer.deliver(["type": "welcome"])
        try rig.peer.request("bad-quantity", "A", revision: 1)
        XCTAssertTrue(spin { a.invokes.count == 1 })
        let call = try XCTUnwrap(a.invokes.first)
        XCTAssertEqual(call["reqId"] as? Int, 1)
        XCTAssertEqual(call["capId"] as? String, "editor")
        XCTAssertEqual(call["routeKind"] as? String, "command")
        XCTAssertEqual(call["routeIndex"] as? Int, 1)
        XCTAssertEqual(call["pathParams"] as? [String: String], ["item": "42"])
        XCTAssertEqual(call["body"] as? [String: Int], ["qty": 7])
        XCTAssertEqual(call["scope"] as? String, "page")
        XCTAssertEqual(call["pageId"] as? String, "A")
        XCTAssertEqual(call["engineEpoch"] as? Int, a.epoch)
        XCTAssertEqual(call["registrationId"] as? String, "r")
        let failure: Frame = ["statusCode": 422, "code": "invalid_quantity", "message": "Use a positive quantity"]
        let callback = a.bus.outbound.first { $0.0.method == "capability.invoke" }?.1
        callback?(a.bus.codec.encodeSuccessEnvelope(nil))
        XCTAssertTrue(rig.peer.responses("bad-quantity").isEmpty)
        XCTAssertNil(a.finish(call, ["error": failure]))
        let response = try XCTUnwrap(rig.peer.responses("bad-quantity").first)
        XCTAssertEqual(response["status"] as? Int, 422)
        XCTAssertEqual((response["body"] as? Frame)?["code"] as? String, "invalid_quantity")
        XCTAssertEqual((response["body"] as? Frame)?["message"] as? String, "Use a positive quantity")
        try rig.peer.request("read", "A", revision: 1, method: "GET")
        XCTAssertTrue(spin { a.invokes.count == 2 })
        let read = try XCTUnwrap(a.invokes.last)
        XCTAssertEqual(read["routeKind"] as? String, "resource")
        XCTAssertEqual(read["routeIndex"] as? Int, 0)
        let close = try XCTUnwrap((a.call("capability.closeBegin", registration) as? Frame)?["closeId"] as? String)
        XCTAssertEqual(rig.registry.snapshot().capabilities.count, 0)
        var drained = false
        a.bus.call("capability.closeAwait", ["engineEpoch": a.epoch, "closeId": close]) {
            XCTAssertNil($0)
            drained = true
        }
        XCTAssertFalse(spin(0.03) { drained })
        XCTAssertNil(a.finish(read))
        XCTAssertTrue(spin { drained })
        XCTAssertNotNil(a.finish(read) as? FlutterError)
        XCTAssertEqual(rig.peer.responses("read").count, 1)
        XCTAssertEqual(rig.peer.responses("read").first?["status"] as? Int, 200)
        for (name, throwsError) in [("native-ok", false), ("native-throw", true)] {
            let selector = try rig.registry.register([
                "id": name, "resources": [["method": "GET", "path": [name]]], "commands": [],
            ]) { _, _, finish in
                if throwsError { throw URLError(.cancelled) }
                finish(.success(["ok": true]))
                finish(.success(["ok": false]))
            }
            try rig.peer.deliver([
                "type": "request", "requestId": name, "method": "GET", "segments": [name], "headers": [:],
                "body": NSNull(),
            ])
            XCTAssertTrue(spin { rig.peer.responses(name).count == 1 })
            XCTAssertEqual(rig.peer.responses(name).first?["status"] as? Int, throwsError ? 500 : 200)
            XCTAssertTrue(try rig.registry.closeAwait(rig.registry.closeBegin(selector), until: .now()))
        }
    }

    func testPublishedHandleKeepsDetachedLeaseUntilConfirmedTermination() throws {
        let rig = Rig()
        let first = Registrar()
        let second = Registrar()
        let handle = first.plugin
        let firstEpoch = first.epoch
        let secondEpoch = second.epoch
        let registration = first.declaration("one", page: "A")
        _ = first.call("capability.register", registration)
        _ = second.call("capability.register", second.declaration("two", page: "B"))
        _ = first.start("first")
        _ = second.start("second")
        try rig.peer.deliver(["type": "welcome"])
        try rig.peer.request("one", "A", revision: 1)
        try rig.peer.request("two", "B", revision: 2)
        XCTAssertTrue(spin { first.invokes.count == 1 && second.invokes.count == 1 })
        let one = try XCTUnwrap(first.invokes.first)
        let two = try XCTUnwrap(second.invokes.first)
        for key in ["engineEpoch", "registrationId", "invocationId"] {
            var wrong = one
            wrong[key] = two[key]
            XCTAssertNotNil(first.finish(wrong) as? FlutterError)
        }
        handle.confirmExecutionEnvironmentTerminated(engineEpoch: firstEpoch)
        XCTAssertTrue(rig.peer.responses("one").isEmpty)
        handle.beginDetach()
        XCTAssertEqual(rig.peer.responses("one").count, 1)
        XCTAssertEqual((rig.peer.responses("one").first?["body"] as? Frame)?["code"] as? String, "result_unknown")
        XCTAssertEqual(rig.registry.snapshot().capabilities.compactMap { $0["pageId"] as? String }, ["B"])
        try rig.peer.request("late", "A", revision: 1)
        XCTAssertEqual(rig.peer.responses("late").first?["status"] as? Int, 410)
        XCTAssertEqual(first.invokes.count, 1)
        let ticket = try XCTUnwrap((first.call("capability.closeBegin", registration) as? Frame)?["closeId"] as? String)
        XCTAssertEqual((first.call("capability.closeBegin", registration) as? Frame)?["closeId"] as? String, ticket)
        var drained = false
        first.bus.call("capability.closeAwait", ["engineEpoch": firstEpoch, "closeId": ticket]) {
            XCTAssertNil($0)
            drained = true
        }
        XCTAssertTrue(rig.peer.responses("two").isEmpty)
        XCTAssertNil(second.finish(two))
        XCTAssertEqual(rig.peer.responses("two").first?["status"] as? Int, 200)
        second.plugin.beginDetach()
        second.plugin.confirmExecutionEnvironmentTerminated(engineEpoch: secondEpoch)
        handle.confirmExecutionEnvironmentTerminated(engineEpoch: secondEpoch)
        handle.beginDetach()
        XCTAssertFalse(spin(0.05) { drained })
        XCTAssertEqual(rig.peer.stops, 0)

        first.published = nil  // Simulate registry teardown with the host still retaining its handle.
        handle.confirmExecutionEnvironmentTerminated(engineEpoch: firstEpoch)
        XCTAssertTrue(spin { drained && rig.peer.stops == 1 })
        handle.confirmExecutionEnvironmentTerminated(engineEpoch: firstEpoch)
        XCTAssertNotNil(first.finish(one) as? FlutterError)
        XCTAssertEqual(rig.peer.responses("one").count, 1)
        XCTAssertEqual(rig.peer.responses("two").count, 1)
    }
}
