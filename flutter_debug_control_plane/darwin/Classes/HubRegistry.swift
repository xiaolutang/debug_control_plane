import Foundation

/// The host owns one registry per control plane. All user and transport callbacks run outside its lock.
final class HubRegistry {
    static let maxRevision = 9_007_199_254_740_991
    typealias Object = [String: Any]
    typealias Reply = (Result<Any, Error>) -> Void
    typealias Handler = (UUID, Object, @escaping Reply) throws -> Void

    typealias ManagedHandler = (UUID, Object, Execution) throws -> Void

    /// A channel acknowledgement or loss of contact may settle the caller
    /// while the registered handler is still executing.
    final class Execution {
        private let settle: (Result<Any, Error>, Bool) -> Void
        fileprivate init(_ settle: @escaping (Result<Any, Error>, Bool) -> Void) { self.settle = settle }
        func reply(_ result: Result<Any, Error>) { settle(result, false) }
        func finish(_ result: Result<Any, Error>) { settle(result, true) }
    }

    enum Failure: String, Error {
        case gone = "page_capability_gone"
        case reentrant = "scope_close_reentrant"
        case exhausted = "registry_revision_exhausted"
        case duplicate = "duplicate_capability"
        case invalid = "invalid_declaration"
    }

    struct Selector: Equatable {
        let id: String
        let pageId: String?
        let scopeRevision: Int
    }

    struct Snapshot {
        let revision: Int
        let capabilities: [Object]
    }

    // Each installation represents a specific socket, including when a restarted hub reuses a generation.
    final class Connection: Equatable {
        // HubTransport preserves protocol integers beyond the Foundation integer range.
        let generation: Any
        fileprivate init(generation: Any) { self.generation = generation }
        static func == (lhs: Connection, rhs: Connection) -> Bool { lhs === rhs }
    }

    struct Batch: Equatable {
        let connection: Connection
        let revision: Int
    }

    private struct Observer {
        let connection: Connection
        let wake: (Connection) -> Void
        let close: () -> Void
        var pending: Int
        var acknowledged: Int
        var inFlight: Batch?

        var notification: (() -> Void)? {
            guard inFlight == nil, pending > acknowledged else { return nil }
            return { [wake, connection] in wake(connection) }
        }
    }

    fileprivate final class Entry {
        let selector: Selector
        let declaration: Object
        let handler: ManagedHandler
        let drained = DispatchGroup()
        var leases = Set<UUID>()

        init(_ selector: Selector, _ declaration: Object, _ handler: @escaping ManagedHandler) {
            self.selector = selector
            self.declaration = declaration
            self.handler = handler
        }
    }

    struct CloseID {
        fileprivate let entry: Entry
        fileprivate let owner: UUID

        func whenDrained(on queue: DispatchQueue, _ action: @escaping () -> Void) {
            entry.drained.notify(queue: queue, execute: action)
        }
    }

    private struct Key: Hashable {
        let id: String
        let pageId: String?
    }

    private let lock = NSLock()
    private let identity = UUID()
    private var revision: Int
    private var entries = [Key: Entry]()
    private var observer: Observer?

    init(initialRevision: Int = 0) {
        precondition((0...Self.maxRevision).contains(initialRevision))
        revision = initialRevision
    }

    private func locked<T>(_ body: () throws -> T) rethrows -> T {
        lock.lock()
        defer { lock.unlock() }
        return try body()
    }

    @discardableResult
    func register(_ declaration: Object, handler: @escaping Handler) throws -> Selector {
        try registerManaged(declaration) { id, request, execution in
            try handler(id, request, execution.finish)
        }
    }

    @discardableResult
    func registerManaged(_ declaration: Object, handler: @escaping ManagedHandler) throws -> Selector {
        // Freeze nested Foundation containers supplied by platform channels before publishing them.
        guard JSONSerialization.isValidJSONObject(declaration),
              var copy = try JSONSerialization.jsonObject(with: JSONSerialization.data(withJSONObject: declaration)) as? Object,
              let id = copy["id"] as? String, !id.isEmpty else { throw Failure.invalid }
        let scope = copy["scope"] ?? "app"
        let page = copy["pageId"] as? String
        guard let scope = scope as? String,
              (scope == "page" && !(page ?? "").isEmpty) || (scope == "app" && copy["pageId"] == nil)
        else { throw Failure.invalid }
        let key = Key(id: id, pageId: page)
        let (selector, notify) = try locked { () throws -> (Selector, (() -> Void)?) in
            guard revision < Self.maxRevision else { throw Failure.exhausted }
            guard entries[key] == nil else { throw Failure.duplicate }
            let selector = Selector(id: id, pageId: page, scopeRevision: revision + 1)
            copy["scope"] = scope
            copy["scopeRevision"] = selector.scopeRevision
            entries[key] = Entry(selector, copy, handler)
            return (selector, commitLocked())
        }
        notify?()
        return selector
    }

    // Release the whole observer outside the lock: a wake closure's captures may re-enter in deinit.
    private func retireObserverLocked() -> (() -> Void)? {
        guard let retired = observer else { return nil }
        observer = nil
        return { withExtendedLifetime(retired) { retired.close() } }
    }

    private func commitLocked() -> (() -> Void)? {
        guard revision < Self.maxRevision else { return nil }
        revision += 1
        if revision == Self.maxRevision {
            return retireObserverLocked()
        }
        observer?.pending = revision
        return observer?.notification
    }

    private func snapshotLocked() -> Snapshot {
        Snapshot(revision: revision, capabilities: entries.values.sorted {
            $0.selector.scopeRevision < $1.selector.scopeRevision
        }.map { $0.declaration })
    }

    func snapshot() -> Snapshot { locked { snapshotLocked() } }

    func install(generation: Any, wake: @escaping (Connection) -> Void, close: @escaping () -> Void)
        throws -> (connection: Connection, baseline: Snapshot) {
        let connection = Connection(generation: generation)
        let result = locked { () -> (Snapshot?, (() -> Void)?) in
            guard revision < Self.maxRevision else { return (nil, close) }
            let oldClose = retireObserverLocked()
            observer = Observer(connection: connection, wake: wake, close: close, pending: 0, acknowledged: 0)
            return (snapshotLocked(), oldClose)
        }
        result.1?()
        guard let baseline = result.0 else { throw Failure.exhausted }
        return (connection, baseline)
    }

    func takeBatch(_ connection: Connection) -> Batch? {
        locked {
            guard let current = observer, current.connection == connection,
                  current.inFlight == nil, current.pending > current.acknowledged else { return nil }
            let batch = Batch(connection: connection, revision: current.pending)
            observer?.inFlight = batch
            return batch
        }
    }

    /// Called only by the socket write completion (enqueueing the write is insufficient).
    func complete(_ batch: Batch, error: Error?) {
        let notify = locked { () -> (() -> Void)? in
            guard let current = observer, current.inFlight == batch else { return nil }
            if error != nil {
                return retireObserverLocked()
            }
            observer?.inFlight = nil
            observer?.acknowledged = batch.revision
            return observer?.notification
        }
        notify?()
    }

    func confirmed(_ connection: Connection) -> Int? {
        locked { observer?.connection == connection ? observer?.acknowledged : nil }
    }

    func stop(_ connection: Connection) {
        let close = locked { () -> (() -> Void)? in
            guard observer?.connection == connection else { return nil }
            return retireObserverLocked()
        }
        close?()
    }

    private func lookupLocked(_ selector: Selector) throws -> Entry {
        guard let entry = entries[Key(id: selector.id, pageId: selector.pageId)],
              entry.selector == selector else { throw Failure.gone }
        return entry
    }

    func invoke(_ selector: Selector, request: Object, reply: @escaping Reply) throws {
        let invocation = UUID()
        let entry = try locked { () throws -> Entry in
            guard revision < Self.maxRevision else { throw Failure.exhausted }
            let entry = try lookupLocked(selector)
            entry.leases.insert(invocation)
            entry.drained.enter()
            return entry
        }
        var replied = false
        let execution = Execution { result, finished in
            let (send, release) = self.locked { () -> (Bool, Bool) in
                let send = !replied
                replied = true
                return (send, finished && entry.leases.remove(invocation) != nil)
            }
            if release { entry.drained.leave() }
            if send { reply(result) }
        }
        do { try entry.handler(invocation, request, execution) }
        catch { execution.finish(.failure(error)) }
    }

    func closeBegin(_ selector: Selector) throws -> CloseID {
        let (ticket, notify) = try locked { () throws -> (CloseID, (() -> Void)?) in
            let entry = try lookupLocked(selector)
            entries.removeValue(forKey: Key(id: selector.id, pageId: selector.pageId))
            return (CloseID(entry: entry, owner: identity), commitLocked())
        }
        notify?()
        return ticket
    }

    private func validateWait(_ id: CloseID, invocation: UUID?) throws {
        guard id.owner == identity else { throw Failure.gone }
        if let invocation, locked({ id.entry.leases.contains(invocation) }) { throw Failure.reentrant }
    }

    func whenDrained(_ id: CloseID, invocation: UUID?, on queue: DispatchQueue, _ action: @escaping () -> Void) throws {
        try validateWait(id, invocation: invocation)
        id.whenDrained(on: queue, action)
    }

    /// A timed-out waiter can retry the same close ID. Only handler completion releases its lease.
    func closeAwait(_ id: CloseID, invocation: UUID? = nil, until deadline: DispatchTime = .distantFuture) throws -> Bool {
        try validateWait(id, invocation: invocation)
        return id.entry.drained.wait(timeout: deadline) == .success
    }
}
