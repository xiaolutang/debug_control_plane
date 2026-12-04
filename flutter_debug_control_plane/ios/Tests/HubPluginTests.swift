import Flutter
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
    func setMessageHandlerOnChannel(_ channel: String, binaryMessageHandler handler: FlutterBinaryMessageHandler?) -> FlutterBinaryMessengerConnection {
        XCTAssertEqual(channel, "debug_control_plane/method")
        self.handler = handler
        return 1
    }
    func cleanUpConnection(_ connection: FlutterBinaryMessengerConnection) { handler = nil }
    func call(_ method: String, _ args: Frame?, _ completion: @escaping (Any?) -> Void) {
        let data = codec.encode(FlutterMethodCall(methodName: method, arguments: args))
        handler!(data) { bytes in
            guard let bytes else { completion(FlutterMethodNotImplemented); return }
            completion(self.codec.decodeEnvelope(bytes))
        }
    }
}

private final class Registrar: NSObject, FlutterPluginRegistrar {
    let bus = Messenger()
    var plugin: DebugControlPlaneFlutterPlugin!
    var viewController: UIViewController? { nil }
    func messenger() -> FlutterBinaryMessenger { bus }
    func publish(_ value: NSObject) { plugin = value as? DebugControlPlaneFlutterPlugin }
    func textures() -> FlutterTextureRegistry { fatalError() }
    func register(_ factory: FlutterPlatformViewFactory, withId factoryId: String) { fatalError() }
    func register(_ factory: FlutterPlatformViewFactory, withId factoryId: String,
                  gestureRecognizersBlockingPolicy: FlutterPlatformViewGestureRecognizersBlockingPolicy) { fatalError() }
    func addMethodCallDelegate(_ delegate: FlutterPlugin, channel: FlutterMethodChannel) { fatalError() }
    func addApplicationDelegate(_ delegate: FlutterPlugin) { fatalError() }
    func addSceneDelegate(_ delegate: FlutterSceneLifeCycleDelegate) { fatalError() }
    func lookupKey(forAsset asset: String) -> String { asset }
    func lookupKey(forAsset asset: String, fromPackage package: String) -> String { asset }
    func valuePublished(byPlugin pluginKey: String) -> NSObject? { plugin }

    override init() {
        super.init()
        DebugControlPlaneFlutterPlugin.register(with: self)
    }

    func call(_ method: String, _ args: Frame? = nil) -> Any? {
        var received = false
        var result: Any?
        bus.call(method, args) { received = true; result = $0 }
        XCTAssertTrue(spin { received })
        return result
    }
    var epoch: Int { (call("engine.describe") as! Frame)["engineEpoch"] as! Int }
    func start(_ id: String, device: String = "local") -> Any? {
        call("plane.startHub", config(id, device: device))
    }
    func config(_ id: String, device: String = "local") -> Frame {
        ["operationId": id, "engineEpoch": epoch, "hubUrl": "ws://127.0.0.1:1/app",
         "deviceId": device, "deviceName": "Simulator", "appId": "test", "appName": "Tests"]
    }
    func declaration(_ id: String, page: String) -> Frame {
        ["engineEpoch": epoch, "capId": "editor", "scope": "page", "pageId": page, "registrationId": id,
         "eventToken": id, "commands": [["method": "POST", "path": ["noop"]], ["method": "POST", "path": ["items", "{item}"]]],
         "resources": [["method": "GET", "path": ["items", "{item}"]]]]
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
    var frames: [Frame] { lock.lock(); defer { lock.unlock() }; return writes }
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
        let frame = fields.merging(["hubProtocol": 2, "instanceId": try XCTUnwrap(frames.first?["instanceId"]), "generation": 1]) { x, _ in x }
        try XCTUnwrap(read)(.success(try HubProtocol.encode(frame)))
    }
    func request(_ id: String, _ page: String, revision: Int, method: String = "POST") throws {
        try deliver(["type": "request", "requestId": id, "method": method, "segments": ["items", "42"],
                     "headers": ["x-dcp-capability-id": "editor", "x-dcp-capability-scope": "page", "x-dcp-page-id": page,
                                 "x-dcp-scope-revision": String(revision)], "body": ["qty": 7]])
    }
    func responses(_ id: String) -> [Frame] { frames.filter { $0["type"] as? String == "response" && $0["requestId"] as? String == id } }
}

private final class Rig {
    let peer = Peer()
    let registry = HubRegistry()
    var builds = 0
    var fail = false
    var retryImmediately = false
    lazy var factory: FlutterHubOwner.Factory = { [unowned self] registry, config in
        self.builds += 1
        return HubDispatcher(registry: registry) { opened, closed, receive in
            HubTransport(configuration: config, available: { !self.fail }, dial: { _ in self.peer }, retry: { retry in if self.retryImmediately { retry() } },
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
    func testEpochRegistrationResolutionAndEvents() throws {
        let rig = Rig(), a = Registrar(), b = Registrar()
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
        XCTAssertEqual((register(changed(["registrationId": "other","eventToken": "other"])) as? FlutterError)?.code, "duplicate")
        XCTAssertEqual((register(changed(["engineEpoch": b.epoch])) as? FlutterError)?.code, "stale_engine_epoch")
        XCTAssertEqual((register(changed(["resources": false])) as? FlutterError)?.code, "invalid_arguments")
        XCTAssertTrue((a.call("unrecognized") as AnyObject?) === FlutterMethodNotImplemented)
        let resolve = { (id: String) in a.call("capability.resolveOrAbort", ["engineEpoch": a.epoch,"registrationId": id]) as? Frame }
        XCTAssertEqual(resolve("r")?["status"] as? String, "committed")
        XCTAssertEqual(resolve("late")?["status"] as? String, "aborted")
        XCTAssertEqual((register(changed(["registrationId": "late"])) as? FlutterError)?.code, "registration_aborted")
        for n in 0..<1022 { _ = resolve("aborted-\(n)") }
        XCTAssertEqual(resolve("overflow")?["status"] as? String, "indeterminate")
        let event: Frame = ["type": "changed", "payload": ["value": 1]]
        XCTAssertEqual((a.call("events.emit", changed(["eventToken":"old", "event":event])) as? FlutterError)?.code, "stale_event_token")
        XCTAssertNil(a.call("events.emit", changed(["event":event])))
        XCTAssertEqual((a.start("op") as? Frame)?["engineEpoch"] as? Int, a.epoch)
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch": a.epoch,"operationId": "op"]))
        XCTAssertEqual((a.start("again") as? Frame)?["engineEpoch"] as? Int, a.epoch)
        XCTAssertEqual((a.call("plane.hubState", ["engineEpoch": a.epoch,"operationId":"op"]) as? FlutterError)?.code,"stale_operation")
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch": a.epoch,"operationId":"again"]))
        XCTAssertEqual(rig.peer.stops, 2)
    }

    func testSharedOwnerAndServiceLifecycle() throws {
        let rig = Rig(), a = Registrar(), b = Registrar()
        rig.fail = true
        for r in [a,b] { XCTAssertEqual((r.start("failed") as? FlutterError)?.code, "hub_start_failed") }
        rig.fail = false
        XCTAssertEqual((a.start("a") as? Frame)?["phase"] as? String, "awaiting_welcome")
        XCTAssertEqual((a.start("dup") as? FlutterError)?.code, "hub_already_started")
        XCTAssertEqual((b.start("wrong", device:"other") as? FlutterError)?.code, "hub_config_conflict")
        XCTAssertEqual((b.start("b") as? Frame)?["operationId"] as? String,"b")
        XCTAssertEqual(rig.builds, 3)
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["operationId"] as? String == "a" } })
        try rig.peer.deliver(["type":"welcome"])
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["generation"] as? Int == 1 } })
        a.plugin.detachFromEngine(for:a)
        XCTAssertEqual(rig.peer.stops, 0)
        XCTAssertNil(b.call("plane.stopHub", ["engineEpoch": b.epoch,"operationId":"b"]))
        XCTAssertEqual(rig.peer.stops, 1)

        FlutterHubOwner.shared = FlutterHubOwner(registry: rig.registry, serviceOwned:true)
        let denied = Registrar()
        XCTAssertEqual((denied.start("s") as? FlutterError)?.code, "hub_service_ownership_required")
        let config = HubTransport.Configuration(url: URL(string:"ws://127.0.0.1:1/app")!, deviceId:"local", deviceName:"Simulator", appId:"test", appName:"Tests")
        let service = try rig.factory(rig.registry, config)
        try service.start()
        FlutterHubOwner.shared = FlutterHubOwner(registry: rig.registry, serviceOwned:true, serviceDispatcher:service, configuration:config)
        let joined = Registrar()
        XCTAssertNotNil(joined.start("s") as? Frame)
        joined.plugin.detachFromEngine(for:joined)
        XCTAssertEqual(rig.peer.stops, 1)
        service.stop()
        XCTAssertEqual(rig.peer.stops, 2)
    }

    func testLateWelcomeCannotReviveSupersededOperation() throws {
        let rig = Rig(), a = Registrar()
        let epoch = a.epoch
        _ = a.start("old")
        let oldRead = try XCTUnwrap(rig.peer.read)
        let hello = try XCTUnwrap(rig.peer.frames.first)
        let late = try HubProtocol.encode(["type":"welcome","instanceId":hello["instanceId"]!,"hubProtocol":2,"generation":20])
        XCTAssertNil(a.call("plane.stopHub", ["engineEpoch":epoch,"operationId":"old"]))
        _ = a.start("new")
        oldRead(.success(late))
        let args: Frame = ["engineEpoch":epoch,"operationId":"new"]
        let state = a.call("plane.hubState", args) as? Frame
        XCTAssertEqual(state?["phase"] as? String, "awaiting_welcome")
        XCTAssertNil(state?["generation"])
        try rig.peer.deliver(["type":"welcome"])
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["generation"] as? Int == 1 } })
        oldRead(.success(late))
        XCTAssertEqual((a.call("plane.hubState", args) as? Frame)?["generation"] as? Int,1)
        XCTAssertEqual((a.call("plane.stopHub", ["engineEpoch":epoch,"operationId":"old"]) as? FlutterError)?.code,"stale_operation")
        XCTAssertNil(a.call("plane.stopHub", args))
    }

    func testStopBeforeDescribeAndRejectStaleEpoch() throws {
        let rig = Rig(), a = Registrar()
        XCTAssertNil(a.call("plane.stopHub", [:]))
        XCTAssertEqual(rig.builds, 0)
        let registration = a.declaration("after-stop", page: "A")
        XCTAssertEqual((a.call("capability.register", registration) as? Frame)?["status"] as? String, "committed")
        _ = a.start("active")
        XCTAssertEqual((a.call("plane.stopHub", [:]) as? FlutterError)?.code, "stale_engine_epoch")
        XCTAssertEqual((a.call("plane.stopHub", ["engineEpoch": a.epoch + 1]) as? FlutterError)?.code, "stale_engine_epoch")
        XCTAssertEqual(rig.peer.stops, 0)
        a.plugin.detachFromEngine(for: a)
    }

    func testConcurrentJoinUsesExistingConfiguration() throws {
        let rig = Rig(), first = Registrar(), conflict = Registrar(), join = Registrar()
        _ = first.start("first")
        let other = conflict.config("other", device: "other"), same = join.config("same")
        var failure: FlutterError?
        var response: Any?
        conflict.bus.call("plane.startHub", other) { failure = $0 as? FlutterError }
        join.bus.call("plane.startHub", same) { response = $0 }
        XCTAssertTrue(spin { failure != nil && response != nil })
        XCTAssertEqual(failure?.code, "hub_config_conflict")
        XCTAssertEqual((response as? Frame)?["operationId"] as? String, "same")
        XCTAssertEqual(rig.builds, 1)
        first.plugin.detachFromEngine(for: first)
        XCTAssertEqual(rig.peer.stops, 0)
        conflict.plugin.detachFromEngine(for: conflict)
        join.plugin.detachFromEngine(for: join)
        XCTAssertEqual(rig.peer.stops, 1)
    }

    func testConcurrentCloseWaitersLeaveWorkersAvailable() throws {
        let rig = Rig(), a = Registrar(), b = Registrar()
        let first = a.declaration("first", page: "A"), second = b.declaration("second", page: "B")
        _ = a.call("capability.register", first)
        _ = b.call("capability.register", second)
        _ = a.start("a")
        _ = b.start("b")
        try rig.peer.deliver(["type": "welcome"])
        try rig.peer.request("held", "A", revision: 1)
        XCTAssertTrue(spin { a.invokes.count == 1 })
        let invocation = try XCTUnwrap(a.invokes.first)
        let epoch = a.epoch
        let close = try XCTUnwrap((a.call("capability.closeBegin", first) as? Frame)?["closeId"] as? String)
        let count = 160
        var completions = Array(repeating: 0, count: count)
        for index in 0..<count {
            a.bus.call("capability.closeAwait", ["engineEpoch": epoch, "closeId": close]) {
                XCTAssertNil($0)
                completions[index] += 1
            }
        }
        a.plugin.detachFromEngine(for: a)
        try rig.peer.request("independent", "B", revision: 2)
        XCTAssertTrue(spin(1) { b.invokes.count == 1 })
        XCTAssertEqual(completions.reduce(0,+), 0)
        XCTAssertNil(a.finish(invocation))
        XCTAssertTrue(spin { completions.allSatisfy { $0 == 1 } })
        XCTAssertTrue(spin { b.invokes.count == 1 })
        XCTAssertNil(b.finish(try XCTUnwrap(b.invokes.first)))
        XCTAssertEqual(rig.peer.responses("independent").first?["status"] as? Int, 200)
        XCTAssertEqual(rig.peer.responses("held").count, 1)
        b.plugin.detachFromEngine(for: b)
    }

    func testGenerationBoundsAcrossFlutterCodec() throws {
        for (digits, representable) in [("9223372036854775807", true), ("9223372036854775808", false),
                                        ("18446744073709551616", false)] {
            let rig = Rig(), a = Registrar()
            _ = a.start("bounds")
            let args: Frame = ["engineEpoch": a.epoch, "operationId": "bounds"]
            let hello = try XCTUnwrap(rig.peer.frames.first?["instanceId"] as? String)
            let welcome = #"{"type":"welcome","hubProtocol":2,"instanceId":"\#(hello)","generation":\#(digits)}"#
            try XCTUnwrap(rig.peer.read)(.success(welcome))
            XCTAssertEqual(FlutterHubOwner.shared.dispatcher?.transport.state, .connected)
            func check(_ frame: Frame) {
                XCTAssertEqual(frame["engineEpoch"] as? Int, a.epoch)
                XCTAssertEqual(frame["operationId"] as? String, "bounds")
                if representable {
                    XCTAssertEqual(frame["phase"] as? String, "connected")
                    XCTAssertEqual(frame["generation"] as? Int64, Int64.max)
                    XCTAssertNil(frame["error"])
                } else {
                    XCTAssertEqual(frame["phase"] as? String, "incompatible")
                    XCTAssertEqual(frame["error"] as? String, "hub_generation_out_of_range")
                    XCTAssertNil(frame["generation"])
                }
            }
            check(try XCTUnwrap(a.call("plane.hubState", args) as? Frame))
            XCTAssertTrue(spin { a.bus.outbound.contains { item in
                guard item.0.method == "plane.hubStateChanged", let values = item.0.arguments as? Frame else { return false }
                return ["connected", "incompatible"].contains(values["phase"] as? String ?? "")
            } })
            check(try XCTUnwrap(a.bus.outbound.last?.0.arguments as? Frame))
            a.plugin.detachFromEngine(for: a)
        }
    }

    func testConcurrentSocketReplacementKeepsConnectedIdentity() throws {
        let rig = Rig(), a = Registrar()
        rig.retryImmediately = true
        _ = a.start("replace")
        let args: Frame = ["engineEpoch": a.epoch, "operationId": "replace"]
        try rig.peer.deliver(["type": "welcome", "generation": 1])
        let finished = DispatchGroup()
        finished.enter()
        DispatchQueue.global().async {
            defer { finished.leave() }
            for generation in 2...100 {
                rig.peer.read?(.failure(URLError(.networkConnectionLost)))
                do { try rig.peer.deliver(["type": "welcome", "generation": generation]) }
                catch { XCTFail(String(describing: error)); return }
            }
        }
        let deadline = Date().addingTimeInterval(3)
        repeat {
            let state = try XCTUnwrap(a.call("plane.hubState", args) as? Frame)
            if state["phase"] as? String == "connected" {
                XCTAssertTrue((1...100).contains(state["generation"] as? Int ?? -1))
            } else { XCTAssertNil(state["generation"]) }
            if Date() >= deadline { XCTFail("Socket replacement did not complete"); break }
        } while finished.wait(timeout: .now()) != .success
        XCTAssertEqual((a.call("plane.hubState", args) as? Frame)?["generation"] as? Int, 100)
        XCTAssertTrue(spin { a.bus.outbound.contains { ($0.0.arguments as? Frame)?["generation"] as? Int == 100 } })
        for (call, _) in a.bus.outbound where call.method == "plane.hubStateChanged" {
            let frame = try XCTUnwrap(call.arguments as? Frame)
            if frame["phase"] as? String == "connected" { XCTAssertNotNil(frame["generation"] as? Int) }
        }
        a.plugin.detachFromEngine(for: a)
    }

    func testConcurrentCreationFailureAndRetry() throws {
        let rig = Rig(), a = Registrar(), b = Registrar()
        let left = a.config("A"), right = b.config("B")
        for fails in [true, false] {
            rig.fail = fails
            var results = [Any?]()
            a.bus.call("plane.startHub", left) { results.append($0) }
            b.bus.call("plane.startHub", right) { results.append($0) }
            // Neither start has completed. A second request on the same engine
            // must fail without withdrawing the first one.
            a.bus.call("plane.startHub", left) { XCTAssertEqual(($0 as? FlutterError)?.code,"hub_already_started") }
            XCTAssertTrue(spin { results.count == 2 })
            if fails {
                XCTAssertEqual(results.compactMap { ($0 as? FlutterError)?.code },["hub_start_failed","hub_start_failed"])
                XCTAssertEqual(rig.builds,1)
            } else {
                XCTAssertEqual(results.compactMap { ($0 as? Frame)?["operationId"] as? String },["A","B"])
                XCTAssertEqual(rig.builds,2)
            }
        }
        a.plugin.detachFromEngine(for:a)
        XCTAssertEqual(rig.peer.stops,0)
        b.plugin.detachFromEngine(for:b)
        XCTAssertEqual(rig.peer.stops,1)
    }

    func testPublicHostServiceInstallation() throws {
        let rig = Rig(), service = DebugControlPlaneHubService(factory: rig.factory)
        try service.install(allowPluginToManageConnection: false)
        let denied = Registrar()
        XCTAssertEqual((denied.start("denied") as? FlutterError)?.code, "hub_service_ownership_required")
        denied.plugin.detachFromEngine(for: denied)
        try service.stop()

        try service.install(allowPluginToManageConnection: true)
        let allowed = Registrar(), before = rig.builds
        XCTAssertNotNil(allowed.start("allowed") as? Frame)
        XCTAssertEqual(rig.builds, before + 1)
        allowed.plugin.detachFromEngine(for: allowed)
        XCTAssertEqual(rig.peer.stops, 1)
        try service.stop()

        try service.start(url: URL(string: "ws://127.0.0.1:1/app")!, deviceId: "local", deviceName: "Simulator",
                          appId: "test", appName: "Tests")
        let joined = Registrar()
        let registration = try service.register(["id":"host","resources":[["method":"GET","path":["host"]]],"commands":[]]) {
            _, reply in reply(.success(["source":"service"]))
        }
        XCTAssertNotNil(joined.start("join") as? Frame)
        XCTAssertEqual(rig.builds, before + 2)
        try rig.peer.deliver(["type":"welcome"])
        try rig.peer.deliver(["type":"request","requestId":"service","method":"GET","segments":["host"],"headers":[:],"body":NSNull()])
        XCTAssertTrue(spin { rig.peer.responses("service").count == 1 })
        XCTAssertEqual((rig.peer.responses("service").first?["body"] as? Frame)?["source"] as? String,"service")
        joined.plugin.detachFromEngine(for: joined)
        XCTAssertEqual(rig.peer.stops, 1)
        var closed = false
        try service.unregister(registration) { closed = true }
        XCTAssertTrue(spin { closed })
        try service.stop()
        XCTAssertEqual(rig.peer.stops, 2)
    }

    func testCommittedRegistrationBeforeDartReceivesReply() throws {
        let rig = Rig(), a = Registrar()
        _ = a.start("prepared")
        defer { a.plugin.detachFromEngine(for:a) }
        try rig.peer.deliver(["type":"welcome"])
        let args = a.declaration("prepared", page:"A")
        var receiveReply: (() -> Void)?
        var acknowledged = false
        a.bus.call("capability.register", args) { reply in
            receiveReply = {
                XCTAssertEqual((reply as? Frame)?["status"] as? String, "committed")
                acknowledged = true
            }
        }
        try rig.peer.request("before-reply","A",revision:1)
        XCTAssertTrue(spin { a.invokes.count == 1 })
        XCTAssertFalse(acknowledged)
        XCTAssertNil(a.finish(try XCTUnwrap(a.invokes.first)))
        XCTAssertEqual(rig.peer.responses("before-reply").first?["status"] as? Int,200)
        let resolved = a.call("capability.resolveOrAbort", ["engineEpoch":a.epoch,"registrationId":"prepared"]) as? Frame
        XCTAssertEqual(resolved?["scopeRevision"] as? Int, 1)
        try XCTUnwrap(receiveReply)()
        XCTAssertTrue(acknowledged)
    }

    func testDispatcherFailureAndNativeCompletion() throws {
        let rig = Rig(), a = Registrar()
        let registration = a.declaration("r", page:"A")
        _ = a.call("capability.register", registration)
        _ = a.start("a")
        defer { a.plugin.detachFromEngine(for:a) }
        try rig.peer.deliver(["type":"welcome"])
        try rig.peer.request("bad-quantity", "A", revision:1)
        XCTAssertTrue(spin { a.invokes.count == 1 })
        let call = try XCTUnwrap(a.invokes.first)
        XCTAssertEqual(call["reqId"] as? Int, 1)
        XCTAssertEqual(call["capId"] as? String,"editor")
        XCTAssertEqual(call["routeKind"] as? String, "command")
        XCTAssertEqual(call["routeIndex"] as? Int,1)
        XCTAssertEqual(call["pathParams"] as? [String:String], ["item":"42"])
        XCTAssertEqual(call["body"] as? [String:Int], ["qty":7])
        XCTAssertEqual(call["scope"] as? String,"page")
        XCTAssertEqual(call["pageId"] as? String,"A")
        XCTAssertEqual(call["engineEpoch"] as? Int,a.epoch)
        XCTAssertEqual(call["registrationId"] as? String,"r")
        let failure: Frame = ["statusCode":422,"code":"invalid_quantity","message":"Use a positive quantity"]
        let callback = a.bus.outbound.first { $0.0.method == "capability.invoke" }?.1
        callback?(a.bus.codec.encodeSuccessEnvelope(nil))
        XCTAssertTrue(rig.peer.responses("bad-quantity").isEmpty)
        XCTAssertNil(a.finish(call, ["error":failure]))
        let response = try XCTUnwrap(rig.peer.responses("bad-quantity").first)
        XCTAssertEqual(response["status"] as? Int,422)
        XCTAssertEqual((response["body"] as? Frame)?["code"] as? String,"invalid_quantity")
        XCTAssertEqual((response["body"] as? Frame)?["message"] as? String,"Use a positive quantity")
        try rig.peer.request("read", "A", revision:1, method:"GET")
        XCTAssertTrue(spin { a.invokes.count == 2 })
        let read = try XCTUnwrap(a.invokes.last)
        XCTAssertEqual(read["routeKind"] as? String,"resource")
        XCTAssertEqual(read["routeIndex"] as? Int,0)
        XCTAssertNil(a.finish(read))
        XCTAssertEqual(rig.peer.responses("read").first?["status"] as? Int,200)
        for (name, throwsError) in [("native-ok", false), ("native-throw", true)] {
            let selector = try rig.registry.register(["id":name,"resources":[["method":"GET","path":[name]]],"commands":[]]) { _,_, finish in
                if throwsError { throw URLError(.cancelled) }
                finish(.success(["ok":true]))
                finish(.success(["ok":false]))
            }
            try rig.peer.deliver(["type":"request","requestId":name,"method":"GET","segments":[name],"headers":[:],"body":NSNull()])
            XCTAssertTrue(spin { rig.peer.responses(name).count == 1 })
            XCTAssertEqual(rig.peer.responses(name).first?["status"] as? Int,throwsError ? 500 : 200)
            XCTAssertTrue(try rig.registry.closeAwait(rig.registry.closeBegin(selector), until:.now()))
        }
    }

    func testDetachedExecutionSuccess() throws { try detachScenario("success") }
    func testDetachedExecutionFailure() throws { try detachScenario("failure") }
    func testDetachedEnvironmentTermination() throws { try detachScenario("termination") }
    func testInvocationTimeoutKeepsLease() throws { try detachScenario("timeout") }
    func testChannelCancellationKeepsLease() throws { try detachScenario("cancel") }

    private func detachScenario(_ end: String) throws {
        let rig = Rig(timeout: end == "timeout" ? 0.5 : 30), a = Registrar(), b = Registrar(), peer = rig.peer
        let aEpoch = a.epoch, bEpoch = b.epoch
        let first = a.declaration("a", page:"A"), second = b.declaration("b", page:"B")
        _ = a.call("capability.register", first)
        _ = b.call("capability.register", second)
        _ = a.start("a")
        _ = b.start("b")
        try peer.deliver(["type":"welcome"])
        try peer.request("one","A",revision:1)
        if end != "timeout" { try peer.request("two","B",revision:2) }
        XCTAssertTrue(spin { a.invokes.count == 1 })
        if end == "timeout" {
            XCTAssertTrue(spin { peer.responses("one").count == 1 })
            try peer.request("two","B",revision:2)
        }
        XCTAssertTrue(spin { b.invokes.count == 1 })
        let one = try XCTUnwrap(a.invokes.first), two = try XCTUnwrap(b.invokes.first)
        XCTAssertEqual(one["reqId"] as? Int,two["reqId"] as? Int)
        for key in ["engineEpoch","registrationId","invocationId"] {
            var wrong = one
            wrong[key] = two[key]
            XCTAssertNotNil(a.finish(wrong) as? FlutterError)
        }
        if end == "termination" {
            a.plugin.detachFromEngine(for:a)
            XCTAssertEqual(rig.registry.snapshot().capabilities.compactMap { $0["pageId"] as? String }, ["B"])
        }
        let ticket = try XCTUnwrap((a.call("capability.closeBegin", first) as? Frame)?["closeId"] as? String)
        XCTAssertEqual((a.call("capability.closeBegin", first) as? Frame)?["closeId"] as? String,ticket)
        var reentrant: FlutterError?
        a.bus.call("capability.closeAwait",["engineEpoch":aEpoch,"closeId":ticket,"invocationId":one["invocationId"]!]) { reentrant = $0 as? FlutterError }
        XCTAssertTrue(spin { reentrant?.code == "scope_close_reentrant" })
        var drained = false
        a.bus.call("capability.closeAwait",["engineEpoch":aEpoch,"closeId":ticket]) { XCTAssertNil($0); drained = true }
        if end == "cancel" {
            let handler = a.bus.outbound.first { $0.0.method == "capability.invoke" }?.1
            handler?(a.bus.codec.encodeErrorEnvelope(FlutterError(code:"cancelled",message:nil,details:nil)))
            XCTAssertTrue(spin { peer.responses("one").count == 1 })
        }
        if end == "timeout" {
            XCTAssertTrue(spin { peer.responses("one").count == 1 })
            XCTAssertFalse(drained)
        }
        if end != "termination" { a.plugin.detachFromEngine(for:a) }
        XCTAssertEqual(peer.responses("one").count,1)
        XCTAssertEqual((peer.responses("one").first?["body"] as? Frame)?["code"] as? String,"result_unknown")
        XCTAssertFalse(spin(0.03) { drained })
        XCTAssertEqual(rig.registry.snapshot().capabilities.compactMap { $0["pageId"] as? String }, ["B"])
        try peer.request("stale","A",revision:1)
        XCTAssertEqual(peer.responses("stale").first?["status"] as? Int,410)
        XCTAssertEqual(a.invokes.count,1)
        XCTAssertTrue(peer.responses("two").isEmpty)
        XCTAssertNil(b.finish(two))
        XCTAssertEqual(peer.responses("two").first?["status"] as? Int,200)
        XCTAssertNil(b.call("plane.stopHub", ["engineEpoch":bEpoch,"operationId":"b"]))
        XCTAssertEqual(peer.stops,0)
        let c = Registrar()
        XCTAssertEqual((c.start("blocked") as? FlutterError)?.code, "hub_cleanup_pending")
        a.plugin.confirmExecutionEnvironmentTerminated(engineEpoch:bEpoch)
        XCTAssertFalse(drained)
        switch end {
        case "termination": a.plugin.confirmExecutionEnvironmentTerminated(engineEpoch:aEpoch)
        case "failure": XCTAssertNil(a.finish(one, ["error":["statusCode":409,"code":"conflict","message":"old edit"]]))
        default: XCTAssertNil(a.finish(one))
        }
        XCTAssertTrue(spin { drained })
        XCTAssertEqual(peer.stops,1)
        XCTAssertNotNil(a.finish(one) as? FlutterError)
        XCTAssertNotNil(c.finish(one) as? FlutterError)
        a.plugin.confirmExecutionEnvironmentTerminated(engineEpoch:aEpoch)
        XCTAssertEqual(peer.responses("one").count,1)
        XCTAssertEqual(peer.responses("two").count,1)
        XCTAssertNotNil(c.start("now") as? Frame)
        c.plugin.detachFromEngine(for:c)
    }
}
