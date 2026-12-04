import Foundation

/// Routes one host registry over one transport. A Session belongs to a concrete socket.
final class HubDispatcher {
    typealias Frame = HubProtocol.Frame
    typealias Connection = HubTransport.Connection
    typealias TransportFactory = (@escaping (Connection) -> Void, @escaping (Connection) -> Void,
                                  @escaping HubTransport.Receiver) -> HubTransport

    private final class Subscription {
        let types: Set<String>
        var pending: [Frame] = []
        var writing = true // The first write is subscribed.
        init(_ types: [String]) { self.types = Set(types) }
    }

    private final class Session {
        let socket: Connection
        let observer: HubRegistry.Connection
        var snapshotWritten = false
        var requests = Set<String>()
        var subscriptions = [String: Subscription]()
        init(_ socket: Connection, _ observer: HubRegistry.Connection) {
            self.socket = socket
            self.observer = observer
        }
    }

    private let queue = DispatchQueue(label: "debug-control-plane.hub-dispatcher")
    private let queueKey = DispatchSpecificKey<Bool>()
    private let handlerQueue: DispatchQueue
    private let registry: HubRegistry
    private let eventCapacity: Int
    private let requestCapacity: Int
    enum Lifecycle {
        case stopped, awaitingWelcome, retrying, incompatible
        case connected(Connection)
    }

    private var session: Session?
    private var lifecycleObservers = [UUID: () -> Void]()
    private(set) var transport: HubTransport!

    convenience init(registry: HubRegistry, configuration: HubTransport.Configuration) {
        self.init(registry: registry) { opened, closed, receive in
            HubTransport(configuration: configuration, opened: opened, closed: closed, receive: receive)
        }
    }

    init(registry: HubRegistry, eventCapacity: Int = 64, requestCapacity: Int = 64,
         handlerQueue: DispatchQueue = .global(), makeTransport: TransportFactory) {
        precondition(eventCapacity > 0 && requestCapacity > 0)
        self.handlerQueue = handlerQueue
        self.requestCapacity = requestCapacity
        self.registry = registry
        self.eventCapacity = eventCapacity
        queue.setSpecific(key: queueKey, value: true)
        transport = makeTransport({ [weak self] socket in self?.serialized { self?.open(socket) } },
                                  { [weak self] socket in self?.serialized { self?.close(socket) } },
                                  { [weak self] frame, socket in self?.serialized { self?.receive(frame, socket) } })
    }

    deinit { if let current = session { registry.stop(current.observer) } }
    func start() throws { try transport.start() }
    func stop() { transport.stop() }
    var consumerCount: Int { serialized { session?.subscriptions.count ?? 0 } }
    var observerConnection: HubRegistry.Connection? { serialized { session?.observer } }

    /// Installation and retirement linearize on this queue. A transport welcome
    /// alone is insufficient for dispatch until the session has been installed.
    var lifecycle: Lifecycle {
        serialized {
            if let session { return .connected(session.socket) }
            switch transport.state {
            case .stopped: return .stopped
            case .handshaking, .connected: return .awaitingWelcome
            case .retrying: return .retrying
            case .incompatible: return .incompatible
            }
        }
    }

    func observeSessionChanges(_ changed: @escaping () -> Void) -> UUID {
        let id = UUID()
        serialized { lifecycleObservers[id] = changed }
        return id
    }

    func removeSessionObserver(_ id: UUID) {
        serialized { lifecycleObservers[id] = nil }
    }

    private func notifySessionChange() {
        for changed in lifecycleObservers.values { DispatchQueue.main.async(execute: changed) }
    }

    private func serialized<T>(_ work: () -> T) -> T {
        if DispatchQueue.getSpecific(key: queueKey) != nil { return work() }
        return queue.sync(execute: work)
    }

    private func open(_ socket: Connection) {
        guard transport.connection === socket else { return }
        do {
            let installed = try registry.install(generation: socket.generation, wake: { [weak self] observer in
                self?.serialized { self?.flush(observer) }
            }, close: { [weak transport] in transport?.invalidate(socket) })
            // Retiring the previous registry observer can synchronously stop or
            // replace this socket before install returns.
            guard transport.connection === socket else {
                registry.stop(installed.connection)
                return
            }
            session = Session(socket, installed.connection)
            notifySessionChange()
        } catch { transport.invalidate(socket) }
    }

    private func close(_ socket: Connection) {
        guard let current = session, current.socket === socket else { return }
        session = nil
        registry.stop(current.observer)
        notifySessionChange()
    }

    private func flush(_ observer: HubRegistry.Connection) {
        guard let current = session, current.observer === observer, current.snapshotWritten,
              let batch = registry.takeBatch(observer) else { return }
        send(["type": "capabilitiesChanged", "registryRevision": batch.revision], current) { [registry] error in
            registry.complete(batch, error: error)
        }
    }

    private func send(_ frame: Frame, _ current: Session, completion: @escaping (Error?) -> Void = { _ in }) {
        do { try transport.send(frame, on: current.socket, completion: completion) }
        catch {
            transport.invalidate(current.socket)
            completion(error)
        }
    }

    private func receive(_ frame: Frame, _ socket: Connection) {
        guard let current = session, current.socket === socket, transport.connection === socket else { return }
        switch frame["type"] as? String {
        case "snapshot":
            let snapshot = registry.snapshot()
            send(["type": "snapshotResult", "requestId": frame["requestId"]!, "registryRevision": snapshot.revision,
                  "capabilities": snapshot.capabilities], current) { [weak self, weak current] error in
                guard let self = self, let current = current, error == nil else { return }
                self.serialized {
                    guard self.session === current, !current.snapshotWritten else { return }
                    current.snapshotWritten = true
                    self.flush(current.observer)
                }
            }
        case "request": request(frame, current)
        case "subscribe":
            let id = frame["subscriptionId"] as! String
            guard current.subscriptions[id] == nil else { return }
            let subscription = Subscription(frame["eventTypes"] as! [String])
            current.subscriptions[id] = subscription
            writeSubscription(["type": "subscribed", "subscriptionId": id], id, subscription, current)
        case "unsubscribe": end(frame["subscriptionId"] as! String, "cancelled", current)
        default: break // HubTransport validates direction before delivery.
        }
    }

    /// A producer publishes directly into the bounded queues of matching consumers.
    func publish(_ event: Frame) {
        serialized {
            guard let current = session else { return }
            for (id, sub) in current.subscriptions where sub.types.isEmpty || sub.types.contains(event["type"] as? String ?? "") {
                if sub.pending.count >= eventCapacity { end(id, "subscription_overflow", current) }
                else if sub.writing { sub.pending.append(event) }
                else { writeEvent(event, id, sub, current) }
            }
        }
    }

    private func end(_ id: String, _ reason: String, _ current: Session) {
        guard current.subscriptions.removeValue(forKey: id) != nil else { return }
        send(["type": "subscriptionEnd", "subscriptionId": id, "reason": reason], current)
    }

    private func writeEvent(_ event: Frame, _ id: String, _ sub: Subscription, _ current: Session) {
        writeSubscription(["type": "event", "subscriptionId": id, "payload": event], id, sub, current)
    }

    private func writeSubscription(_ frame: Frame, _ id: String, _ sub: Subscription, _ current: Session) {
        sub.writing = true
        send(frame, current) { [weak self, weak current, weak sub] error in
            guard let self = self, let current = current, let sub = sub, error == nil else { return }
            self.serialized {
                guard self.session === current, current.subscriptions[id] === sub else { return }
                if sub.pending.isEmpty { sub.writing = false }
                else { self.writeEvent(sub.pending.removeFirst(), id, sub, current) }
            }
        }
    }

    struct RouteError: Error {
        let status: Int
        let body: Frame
        init(_ status: Int, _ code: String, _ message: String) {
            self.status = status
            self.body = ["ok": false, "code": code, "message": message]
        }

        static func expired(pageId: String?) -> RouteError {
            if pageId != nil {
                return RouteError(410, "page_capability_gone", "Page capability is no longer available. Refresh /hello before invoking tools.")
            }
            return RouteError(409, "capability_scope_expired", "Capability scope mirror expired. Refresh /hello before invoking tools.")
        }
    }

    static func route(in declaration: Frame, method: String, segments: [String]) -> Frame? {
        let resource = method == "GET"
        let routes = declaration[resource ? "resources" : "commands"] as? [Frame] ?? []
        for (index, route) in routes.enumerated() {
            guard route["method"] as? String == method, let path = route["path"] as? [String],
                  path.count == segments.count else { continue }
            var params = [String: String]()
            let matches = zip(path, segments).allSatisfy { pattern, value in
                if !value.isEmpty && pattern.range(of: #"^\{[^{}]+\}$"#, options: .regularExpression) != nil {
                    params[String(pattern.dropFirst().dropLast())] = value
                    return true
                }
                return pattern == value
            }
            if matches { return ["routeKind": resource ? "resource" : "command", "routeIndex": index, "pathParams": params] }
        }
        return nil
    }

    private func resolve(_ frame: Frame) throws -> HubRegistry.Selector {
        let headers = frame["headers"] as! [String: String]
        var selector = [String: String]()
        let names: Set<String> = ["x-dcp-capability-id", "x-dcp-capability-scope", "x-dcp-page-id", "x-dcp-scope-revision"]
        for (key, value) in headers where names.contains(key.lowercased()) {
            guard selector.updateValue(value, forKey: key.lowercased()) == nil else { throw RouteError(400, "selector_conflict", "Conflicting capability selector.") }
        }
        let scope = selector["x-dcp-capability-scope"] ?? "app"
        let id = selector["x-dcp-capability-id"], page = selector["x-dcp-page-id"]
        let revision = selector["x-dcp-scope-revision"]
        guard selector.isEmpty || (id?.isEmpty == false && selector["x-dcp-capability-scope"] != nil),
              (scope == "app" && page == nil) || (scope == "page" && page?.isEmpty == false && revision != nil)
        else { throw RouteError(400, "selector_conflict", "Conflicting capability selector.") }

        let scoped = registry.snapshot().capabilities.filter { cap in
            cap["scope"] as? String == scope && cap["pageId"] as? String == page &&
            (id == nil || cap["id"] as? String == id) &&
            (revision == nil || revision == String(cap["scopeRevision"] as! Int))
        }
        if scoped.isEmpty && revision != nil { throw RouteError.expired(pageId: page) }
        let method = frame["method"] as! String, segments = frame["segments"] as! [String]
        let match = scoped.first { Self.route(in: $0, method: method, segments: segments) != nil }
        guard let cap = match else { throw RouteError(404, "not_found", "Endpoint was not found.") }
        return HubRegistry.Selector(id: cap["id"] as! String, pageId: page, scopeRevision: cap["scopeRevision"] as! Int)
    }

    private func request(_ frame: Frame, _ current: Session) {
        let id = frame["requestId"] as! String
        guard !current.requests.contains(id) else { return }
        guard current.requests.count < requestCapacity else {
            let busy = RouteError(503, "busy", "Too many in-flight requests.")
            send(["type": "response", "requestId": id, "status": busy.status, "body": busy.body], current)
            return
        }
        current.requests.insert(id)
        let finish: HubRegistry.Reply = { [weak self, weak current] result in
            guard let self = self, let current = current else { return }
            self.serialized {
                guard self.session === current, current.requests.remove(id) != nil else { return }
                let status: Int, body: Any
                switch result {
                case .success(let value): (status, body) = (200, value)
                case .failure(let error):
                    let failure = (error as? RouteError) ?? RouteError(500, "internal_error", String(describing: error))
                    (status, body) = (failure.status, failure.body)
                }
                self.send(["type": "response", "requestId": id, "status": status, "body": body], current)
            }
        }
        do {
            var request = frame
            if frame["method"] as? String == "GET" { request["body"] = Frame() }
            else if !(frame["body"] is NSDictionary) {
                throw RouteError(400, "invalid_request", "Request body must be valid JSON object.")
            }
            let selector = try resolve(request)
            // Host code may block or complete on any queue. The registry rechecks the
            // exact selector under its lease lock before invoking the handler.
            handlerQueue.async { [registry, request] in
                let reply: HubRegistry.Reply = { result in
                    if case .failure(let error) = result, error as? HubRegistry.Failure == .gone {
                        finish(.failure(RouteError.expired(pageId: selector.pageId)))
                    } else { finish(result) }
                }
                do { try registry.invoke(selector, request: request, reply: reply) }
                catch { reply(.failure(error)) }
            }
        } catch { finish(.failure(error)) }
    }
}
