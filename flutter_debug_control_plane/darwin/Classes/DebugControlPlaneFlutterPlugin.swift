import Foundation
import CoreFoundation
#if os(iOS)
import Flutter
#elseif os(macOS)
import FlutterMacOS
#endif

private typealias Object = [String: Any]
private struct ChannelFailure: Error {
    let code: String
    init(_ code: String) { self.code = code }
}

private func string(_ args: Object, _ key: String) throws -> String {
    guard let value = args[key] as? String, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    else { throw ChannelFailure("invalid_arguments") }
    return value
}

private func integer(_ value: Any?) -> Int? {
    guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
          !["f", "d"].contains(String(cString: number.objCType)) else { return nil }
    return Int(exactly: number.int64Value)
}

private func flutterError(_ error: Error) -> FlutterError {
    let code = (error as? ChannelFailure)?.code ?? (error as? HubRegistry.Failure)?.rawValue ?? "hub_start_failed"
    return FlutterError(code: code, message: String(describing: error), details: nil)
}

extension HubTransport.Configuration: Equatable {
    static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.url == rhs.url && lhs.deviceId == rhs.deviceId && lhs.deviceName == rhs.deviceName &&
            lhs.appId == rhs.appId && lhs.appName == rhs.appName
    }
}

/// Engine lifecycle, registrations and outbound MethodChannel calls are confined to the
/// platform thread. The dispatcher runs handlers off that thread and asynchronously delivers here.
final class FlutterHubOwner {
    typealias Factory = (HubRegistry, HubTransport.Configuration) throws -> HubDispatcher
    static var shared = FlutterHubOwner()
    let registry: HubRegistry
    let invocationTimeout: TimeInterval
    private let factory: Factory
    private let serviceOwned: Bool
    private let mayManage: Bool
    private let serviceConfiguration: HubTransport.Configuration?
    private(set) var dispatcher: HubDispatcher?
    private var configuration: HubTransport.Configuration?
    private var users = Set<Int>()
    private var draining = Set<Int>()
    private var closing = false
    private var attachments = Set<Int>()
    private static var epoch = 0
    var idle: Bool { attachments.isEmpty && users.isEmpty && draining.isEmpty }
    var canReplace: Bool { idle && !serviceOwned }
    func detach(_ epoch: Int) { attachments.remove(epoch) }

    init(registry: HubRegistry = HubRegistry(), serviceOwned: Bool = false,
         serviceDispatcher: HubDispatcher? = nil, configuration: HubTransport.Configuration? = nil,
         mayManageConnection: Bool = false, invocationTimeout: TimeInterval = 30,
         factory: @escaping Factory = { HubDispatcher(registry: $0, configuration: $1) }) {
        self.registry = registry
        self.invocationTimeout = invocationTimeout
        self.factory = factory
        self.serviceOwned = serviceOwned
        self.mayManage = mayManageConnection
        dispatcher = serviceDispatcher
        self.configuration = configuration
        serviceConfiguration = serviceDispatcher == nil ? nil : configuration
    }

    func attach() -> Int {
        precondition(Thread.isMainThread)
        Self.epoch += 1
        attachments.insert(Self.epoch)
        return Self.epoch
    }

    private struct Start {
        let epoch: Int
        let configuration: HubTransport.Configuration
        let completion: (Result<Void, Error>) -> Void
    }
    private var starts = [Start]()

    func acquire(_ epoch: Int, _ configuration: HubTransport.Configuration, completion: @escaping (Result<Void, Error>) -> Void) {
        let first = starts.isEmpty
        starts.append(Start(epoch: epoch, configuration: configuration, completion: completion))
        if first { DispatchQueue.main.async { self.createOrJoin() } }
    }

    private func createOrJoin() {
        let batch = starts
        starts.removeAll()
        // Only the creation attempt is shared. Each join validates its own
        // configuration against the connection that is actually installed.
        var creationFailure: (HubTransport.Configuration, Error)?
        let results = batch.map { request -> Result<Void, Error> in
            if let (config, error) = creationFailure {
                return .failure(config == request.configuration ? error : ChannelFailure("hub_config_conflict"))
            }
            return Result {
                try acquireNow(request.epoch, request.configuration) { error in
                    creationFailure = (request.configuration, error)
                }
            }
        }
        for (request, result) in zip(batch, results) { request.completion(result) }
    }

    func cancelStart(_ epoch: Int) {
        guard let index = starts.firstIndex(where: { $0.epoch == epoch }) else { return }
        let cancelled = starts.remove(at: index)
        cancelled.completion(.failure(ChannelFailure("stale_operation")))
    }

    private func acquireNow(_ epoch: Int, _ requested: HubTransport.Configuration, creationFailed: (Error) -> Void) throws {
        guard !closing && !draining.contains(epoch) else { throw ChannelFailure("hub_cleanup_pending") }
        guard !users.contains(epoch) else { throw ChannelFailure("hub_already_started") }
        if let configuration, configuration != requested { throw ChannelFailure("hub_config_conflict") }
        if serviceOwned && !mayManage {
            guard serviceConfiguration == requested, let dispatcher,
                  dispatcher.transport.state != .stopped else { throw ChannelFailure("hub_service_ownership_required") }
        }
        users.insert(epoch)
        do {
            if dispatcher == nil {
                let new = try factory(registry, requested)
                try new.start()
                dispatcher = new
                configuration = requested
            }
        } catch {
            users.remove(epoch)
            creationFailed(error)
            throw error
        }
    }

    func release(_ epoch: Int, pending: Bool) {
        users.remove(epoch)
        if pending { draining.insert(epoch) }
        else { draining.remove(epoch) }
        guard users.isEmpty else { return }
        closing = !draining.isEmpty
        if !closing && serviceConfiguration == nil {
            dispatcher?.stop()
            dispatcher = nil
            configuration = nil
        }
    }
}

/// Install on the platform thread before registering the first Flutter engine.
/// The native service can register handlers on the same registry and explicitly own
/// the transport, or grant the plugin permission to manage a connection on its behalf.
public final class DebugControlPlaneHubService {
    private let registry = HubRegistry()
    private var owner: FlutterHubOwner?
    private var dispatcher: HubDispatcher?
    private var nativeEntries = [String: HubRegistry.Selector]()

    private let factory: FlutterHubOwner.Factory

    public convenience init() { self.init { HubDispatcher(registry: $0, configuration: $1) } }
    init(factory: @escaping FlutterHubOwner.Factory) { self.factory = factory }

    public func install(allowPluginToManageConnection: Bool) throws {
        try installOwner(dispatcher: nil, configuration: nil, allowManagement: allowPluginToManageConnection)
    }

    public func start(url: URL, deviceId: String, deviceName: String, appId: String, appName: String) throws {
        precondition(Thread.isMainThread)
        guard owner == nil, FlutterHubOwner.shared.canReplace else {
            throw ChannelFailure("hub_already_started")
        }
        let config = HubTransport.Configuration(url: url, deviceId: deviceId, deviceName: deviceName, appId: appId, appName: appName)
        let connection = try factory(registry, config)
        try connection.start()
        do { try installOwner(dispatcher: connection, configuration: config, allowManagement: false) }
        catch { connection.stop(); throw error }
        dispatcher = connection
    }

    private func installOwner(dispatcher: HubDispatcher?, configuration: HubTransport.Configuration?, allowManagement: Bool) throws {
        precondition(Thread.isMainThread)
        guard FlutterHubOwner.shared.canReplace, owner == nil else { throw ChannelFailure("hub_already_started") }
        let installed = FlutterHubOwner(registry: registry, serviceOwned: true, serviceDispatcher: dispatcher,
                                       configuration: configuration, mayManageConnection: allowManagement, factory: factory)
        FlutterHubOwner.shared = installed
        owner = installed
    }

    /// Native handlers use the registry's ordinary completion semantics.
    public func register(_ declaration: [String: Any],
                         handler: @escaping ([String: Any], @escaping (Result<Any, Error>) -> Void) throws -> Void) throws -> String {
        precondition(Thread.isMainThread)
        let selector = try registry.register(declaration) { _, request, reply in try handler(request, reply) }
        let id = UUID().uuidString
        nativeEntries[id] = selector
        return id
    }

    public func unregister(_ id: String, completion: @escaping () -> Void) throws {
        precondition(Thread.isMainThread)
        guard let selector = nativeEntries.removeValue(forKey: id) else { throw ChannelFailure("not_registered") }
        let close = try registry.closeBegin(selector)
        close.whenDrained(on: .main, completion)
    }

    public func stop() throws {
        precondition(Thread.isMainThread)
        guard let owner, owner === FlutterHubOwner.shared else { return }
        guard owner.idle else { throw ChannelFailure("hub_cleanup_pending") }
        dispatcher?.stop()
        dispatcher = nil
        FlutterHubOwner.shared = FlutterHubOwner()
        self.owner = nil
    }
}

public final class DebugControlPlaneFlutterPlugin: NSObject, FlutterPlugin {
    private final class Registration {
        let declaration: Object
        let token: String
        let selector: HubRegistry.Selector
        var close: (id: String, ticket: HubRegistry.CloseID)?
        init(_ declaration: Object, _ token: String, _ selector: HubRegistry.Selector) {
            self.declaration = declaration
            self.token = token
            self.selector = selector
        }
        var committed: Object {
            ["status": "committed", "eventToken": token, "scopeRevision": selector.scopeRevision,
             "capId": selector.id, "scope": selector.pageId == nil ? "app" : "page"]
                .merging(selector.pageId.map { ["pageId": $0] } ?? [:]) { first, _ in first }
        }
    }

    private struct Pending {
        let id: UUID
        let registration: String
        let execution: HubRegistry.Execution
    }

    private let channel: FlutterMethodChannel
    private let owner: FlutterHubOwner
    /// Stable identity of this published plugin instance for host termination confirmation.
    public let epoch: Int
    private var starting: String?
    private var operation: String?
    private var detached = false
    private var stopping = false
    private var nextRequest = 0
    private var registrations = [String: Registration]()
    private var aborted = Set<String>()
    private var usedOperations = Set<String>()
    private var pending = [Int: Pending]()
    private var handshakeTimer: Timer?
    private var sessionObserver: UUID?
    private var lastState: NSDictionary?
    private let limit = 1024
    static let unknown = HubDispatcher.RouteError(500, "result_unknown", "Handler execution could not be confirmed.")

    private init(channel: FlutterMethodChannel, owner: FlutterHubOwner) {
        self.channel = channel
        self.owner = owner
        epoch = owner.attach()
    }

    public static func register(with registrar: FlutterPluginRegistrar) {
        #if os(iOS)
        let messenger = registrar.messenger()
        #else
        let messenger = registrar.messenger
        #endif
        let channel = FlutterMethodChannel(name: "debug_control_plane/method", binaryMessenger: messenger)
        let instance = DebugControlPlaneFlutterPlugin(channel: channel, owner: FlutterHubOwner.shared)
        channel.setMethodCallHandler { [weak instance] call, result in
            guard let instance else { result(FlutterMethodNotImplemented); return }
            instance.handle(call, result: result)
        }
        registrar.publish(instance)
    }

    #if os(iOS)
    public func detachFromEngine(for registrar: FlutterPluginRegistrar) { beginDetach() }
    #endif

    /// A macOS host retains the instance published in its engine's plugin registry.
    /// On the platform thread, call this before shutting down that engine's channel.
    /// Keep the instance until execution in that specific engine has ended.
    public func beginDetach() {
        precondition(Thread.isMainThread)
        guard !detached else { return }
        detached = true
        _ = stop()
        owner.detach(epoch)
        // Keep the published handler available for an identity-matched terminal fill-in
        // on this messenger until the embedding tears it down.
    }

    /// After beginDetach, call on the platform thread once the host independently
    /// confirms this engine's execution environment has terminated. Timeouts,
    /// channel cancellation and application lifecycle notifications cannot confirm termination.
    public func confirmExecutionEnvironmentTerminated(engineEpoch: Int) {
        precondition(Thread.isMainThread)
        guard detached, engineEpoch == epoch else { return }
        let unfinished = pending
        pending.removeAll()
        for item in unfinished.values { item.execution.finish(.failure(Self.unknown)) }
        finishCleanup()
    }

    private func state() -> Object {
        var result: Object = ["engineEpoch": epoch, "operationId": operation as Any? ?? NSNull(), "phase": "stopped"]
        guard operation != nil, let dispatcher = owner.dispatcher else { return result }
        switch dispatcher.lifecycle {
        case .stopped: break
        case .awaitingWelcome: result["phase"] = "awaiting_welcome"
        case .connected(let connection):
            // HubProtocol decodes exactly into Int64, UInt64 or HubLargeInteger.
            // FlutterStandardMethodCodec only represents signed 64-bit integers.
            guard let generation = connection.generation as? Int64, generation > 0 else {
                result["phase"] = "incompatible"
                result["error"] = "hub_generation_out_of_range"
                return result
            }
            result["phase"] = "connected"
            result["generation"] = generation
        case .retrying: result["phase"] = "retrying"
        case .incompatible: result["phase"] = "incompatible"
        }
        return result
    }

    private func publishState(_ expected: String) {
        guard operation == expected, !detached else { return }
        let current = state() as NSDictionary
        // Pre-welcome failures and retries have no session to retire. Sample only
        // during that interval. Installed/retired sessions notify us directly.
        if ["awaiting_welcome", "retrying"].contains(current["phase"] as? String ?? "") {
            if handshakeTimer == nil {
                handshakeTimer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
                    self?.publishState(expected)
                }
            }
        } else {
            handshakeTimer?.invalidate()
            handshakeTimer = nil
        }
        guard lastState != current else { return }
        lastState = current
        channel.invokeMethod("plane.hubStateChanged", arguments: current)
    }

    private func start(_ args: Object, result: @escaping FlutterResult) throws {
        guard starting == nil, operation == nil else { throw ChannelFailure("hub_already_started") }
        guard !stopping else { throw ChannelFailure("hub_cleanup_pending") }
        let id = try string(args, "operationId")
        guard !usedOperations.contains(id) else { throw ChannelFailure("stale_operation") }
        guard let url = URL(string: try string(args, "hubUrl")), ["ws", "wss"].contains(url.scheme),
              url.host?.isEmpty == false, url.path == "/app", url.user == nil, url.password == nil,
              url.query == nil, url.fragment == nil else { throw ChannelFailure("invalid_arguments") }
        let config = try HubTransport.Configuration(url: url, deviceId: string(args, "deviceId"),
            deviceName: string(args, "deviceName"), appId: string(args, "appId"), appName: string(args, "appName"))
        starting = id
        owner.acquire(epoch, config) { [self] outcome in
            starting = nil
            switch outcome {
            case .failure(let error): result(flutterError(error))
            case .success:
                usedOperations.insert(id)
                operation = id
                lastState = nil
                sessionObserver = owner.dispatcher?.observeSessionChanges { [weak self] in self?.publishState(id) }
                DispatchQueue.main.async { [weak self] in self?.publishState(id) }
                result(state())
            }
        }
    }

    private func begin(_ entry: Registration) throws -> (id: String, ticket: HubRegistry.CloseID) {
        if let close = entry.close { return close }
        let close = (UUID().uuidString, try owner.registry.closeBegin(entry.selector))
        entry.close = close
        return close
    }

    private func stop() -> Object? {
        owner.cancelStart(epoch)
        operation = nil
        if let sessionObserver { owner.dispatcher?.removeSessionObserver(sessionObserver) }
        sessionObserver = nil
        handshakeTimer?.invalidate()
        handshakeTimer = nil
        stopping = true
        for entry in registrations.values { _ = try? begin(entry) }
        for item in pending.values { item.execution.reply(.failure(Self.unknown)) }
        finishCleanup()
        return stopping ? ["pendingCleanup": true, "outcomeUnknown": true] : nil
    }

    private func finishCleanup() {
        guard stopping else { return }
        let tickets = registrations.values.compactMap { $0.close?.ticket }
        let waiting = tickets.filter { (try? owner.registry.closeAwait($0, until: .now())) != true }
        owner.release(epoch, pending: !waiting.isEmpty)
        if waiting.isEmpty { stopping = false }
        else if !watching {
            watching = true
            let drained = DispatchGroup()
            for ticket in waiting {
                drained.enter()
                ticket.whenDrained(on: .main) { drained.leave() }
            }
            drained.notify(queue: .main) { self.watching = false; self.finishCleanup() }
        }
    }
    private var watching = false

    private func register(_ args: Object, id: String) throws -> Object {
        guard !stopping else { throw ChannelFailure("hub_cleanup_pending") }
        let cap = try string(args, "capId"), token = try string(args, "eventToken")
        var declaration = args
        for key in ["engineEpoch", "registrationId", "eventToken", "capId"] { declaration.removeValue(forKey: key) }
        declaration["id"] = cap
        guard let scope = declaration["scope"] as? String,
              args["pageName"] == nil || args["pageName"] is String,
              scope == "app" && declaration["pageId"] == nil || scope == "page" && (try? string(args, "pageId")) != nil
        else { throw ChannelFailure("invalid_arguments") }
        for key in ["resources", "commands"] {
            guard let routes = declaration[key] as? [Object], routes.allSatisfy({ route in
                guard let path = route["path"] as? [String], let method = route["method"] as? String else { return false }
                return (route["description"] == nil || route["description"] is String) && !path.isEmpty && path.allSatisfy { !$0.isEmpty } && (key == "resources" ? method == "GET" : method == "POST")
            }) else { throw ChannelFailure("invalid_arguments") }
        }
        if let old = registrations[id] {
            guard old.close == nil else { throw ChannelFailure("registration_closed") }
            guard old.token == token, NSDictionary(dictionary: old.declaration).isEqual(to: declaration)
            else { throw ChannelFailure("registration_conflict") }
            return old.committed
        }
        guard !aborted.contains(id) else { throw ChannelFailure("registration_aborted") }
        guard registrations.count + aborted.count < limit else { throw ChannelFailure("registration_limit") }
        guard !registrations.values.contains(where: { $0.token == token }) else { throw ChannelFailure("event_token_reused") }
        do {
            let selector = try owner.registry.registerManaged(declaration) { [weak self] invocation, request, execution in
                DispatchQueue.main.async {
                    guard let self, !self.detached, !self.stopping, self.registrations[id]?.close == nil,
                          let entry = self.registrations[id] else {
                        execution.finish(.failure(HubRegistry.Failure.gone))
                        return
                    }
                    self.deliver(entry, id: id, invocation: invocation, request: request, execution: execution)
                }
            }
            let entry = Registration(declaration, token, selector)
            registrations[id] = entry
            return entry.committed
        } catch HubRegistry.Failure.duplicate { throw ChannelFailure("duplicate") }
    }

    private func deliver(_ entry: Registration, id: String, invocation: UUID, request: Object, execution: HubRegistry.Execution) {
        guard let method = request["method"] as? String, let segments = request["segments"] as? [String],
              var args = HubDispatcher.route(in: entry.declaration, method: method, segments: segments) else {
            execution.finish(.failure(HubRegistry.Failure.gone))
            return
        }
        nextRequest += 1
        let number = nextRequest
        pending[number] = Pending(id: invocation, registration: id, execution: execution)
        args["capId"] = entry.selector.id
        args["scope"] = entry.declaration["scope"]
        args["pageId"] = entry.selector.pageId
        args["body"] = request["body"]
        args["reqId"] = number
        args["registrationId"] = id
        args["invocationId"] = invocation.uuidString
        args["engineEpoch"] = epoch
        guard JSONSerialization.isValidJSONObject(args) else {
            pending.removeValue(forKey: number)
            execution.finish(.failure(HubDispatcher.RouteError(400, "invalid_request", "Request contains values unsupported by the Flutter channel.")))
            return
        }
        channel.invokeMethod("capability.invoke", arguments: args) { reply in
            if reply is FlutterError || (reply as AnyObject?) === FlutterMethodNotImplemented {
                execution.reply(.failure(Self.unknown))
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + owner.invocationTimeout) { [weak self] in
            self?.pending[number]?.execution.reply(.failure(Self.unknown))
        }
    }

    private func complete(_ args: Object) throws {
        guard let req = integer(args["reqId"]), let record = pending[req],
              let invocation = args["invocationId"] as? String, record.id.uuidString == invocation,
              args["registrationId"] as? String == record.registration else { throw ChannelFailure("stale_invocation") }
        let outcome: Result<Any, Error>
        if args["error"] == nil, let value = args["result"] as? Object { outcome = .success(value) }
        else if args["result"] == nil, let error = args["error"] as? Object,
                let status = integer(error["statusCode"]), (100...599).contains(status),
                let code = error["code"] as? String, let message = error["message"] as? String {
            outcome = .failure(HubDispatcher.RouteError(status, code, message))
        } else { throw ChannelFailure("invalid_arguments") }
        pending.removeValue(forKey: req)
        record.execution.finish(outcome)
        finishCleanup()
    }

    private func matching(_ args: Object) throws -> Registration {
        guard let id = args["registrationId"] as? String, let entry = registrations[id],
              args["capId"] as? String == entry.selector.id, args["scope"] as? String == entry.declaration["scope"] as? String,
              (args["pageId"] == nil || args["pageId"] is String),
              args["pageId"] as? String == entry.selector.pageId else { throw ChannelFailure("not_registered") }
        return entry
    }

    public func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
        precondition(Thread.isMainThread)
        do {
            if call.method == "engine.describe", !detached { result(["engineEpoch": epoch]); return }
            let methods = ["plane.startHub", "plane.stopHub", "plane.hubState", "capability.register", "capability.resolveOrAbort",
                           "capability.closeBegin", "capability.closeAwait", "capability.invoke.result", "events.emit"]
            guard methods.contains(call.method) else { result(FlutterMethodNotImplemented); return }
            guard let args = call.arguments as? Object else { throw ChannelFailure("invalid_arguments") }
            // Dart can stop a fresh bridge before engine.describe has returned.
            if call.method == "plane.stopHub", args.isEmpty, !detached, !stopping,
               starting == nil, operation == nil, registrations.isEmpty, pending.isEmpty {
                result(nil)
                return
            }
            guard integer(args["engineEpoch"]) == epoch,
                  !detached || call.method == "capability.invoke.result" || call.method == "capability.closeAwait" || call.method == "capability.closeBegin"
            else { throw ChannelFailure("stale_engine_epoch") }
            switch call.method {
            case "plane.startHub": try start(args, result: result)
            case "plane.stopHub", "plane.hubState":
                if call.method == "plane.hubState" || args["operationId"] != nil {
                    let expected = operation ?? starting
                    if expected != args["operationId"] as? String ||
                        (args["operationId"] != nil && !(args["operationId"] is String || args["operationId"] is NSNull)) {
                        throw ChannelFailure("stale_operation")
                    }
                }
                result(call.method == "plane.stopHub" ? stop() : state())
            case "capability.register": result(try register(args, id: string(args, "registrationId")))
            case "capability.resolveOrAbort":
                let id = try string(args, "registrationId")
                if let entry = registrations[id] {
                    guard entry.close == nil else { throw ChannelFailure("registration_closed") }
                    result(entry.committed)
                } else if aborted.contains(id) || registrations.count + aborted.count < limit {
                    aborted.insert(id)
                    result(["status": "aborted"])
                } else { result(["status": "indeterminate"]) }
            case "capability.closeBegin":
                let entry = try matching(args)
                guard !detached || entry.close != nil else { throw ChannelFailure("stale_engine_epoch") }
                result(["closeId": try begin(entry).id])
            case "capability.closeAwait":
                let id = try string(args, "closeId")
                guard let close = registrations.values.compactMap({ $0.close }).first(where: { $0.id == id })
                else { throw ChannelFailure("not_registered") }
                let invocation = (args["invocationId"] as? String).flatMap(UUID.init(uuidString:))
                try owner.registry.whenDrained(close.ticket, invocation: invocation, on: .main) { result(nil) }
            case "capability.invoke.result": try complete(args); result(nil)
            case "events.emit":
                let entry = try matching(args)
                guard entry.close == nil, args["eventToken"] as? String == entry.token else { throw ChannelFailure("stale_event_token") }
                guard let event = args["event"] as? Object, event["type"] is String,
                      event["payload"] is Object else { throw ChannelFailure("invalid_arguments") }
                owner.dispatcher?.publish(event)
                result(nil)
            default: result(FlutterMethodNotImplemented)
            }
        } catch { result(flutterError(error)) }
    }
}
