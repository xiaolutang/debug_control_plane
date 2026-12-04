import Foundation

protocol HubSocket: AnyObject {
    func send(_ text: String, completion: @escaping (Error?) -> Void)
    func receive(_ completion: @escaping (Result<String, Error>) -> Void)
    func close()
}

@available(iOS 13.0, macOS 10.15, *)
private final class FoundationHubSocket: HubSocket {
    private let session = URLSession(configuration: .ephemeral)
    private let task: URLSessionWebSocketTask

    init(url: URL) {
        task = session.webSocketTask(with: url)
        task.maximumMessageSize = HubProtocol.maxFrameBytes
        task.resume()
    }

    func send(_ text: String, completion: @escaping (Error?) -> Void) {
        task.send(.string(text), completionHandler: completion)
    }

    func receive(_ completion: @escaping (Result<String, Error>) -> Void) {
        task.receive { [task] result in
            switch result {
            case .success(.string(let text)): completion(.success(text))
            case .success: completion(.failure(HubProtocolError.invalidFrame))
            case .failure(let error):
                if task.closeReason == Data("protocol_incompatible".utf8) {
                    completion(.failure(HubProtocolError.protocolIncompatible))
                } else {
                    completion(.failure(error))
                }
            }
        }
    }

    func close() {
        task.cancel(with: .goingAway, reason: nil)
        session.invalidateAndCancel()
    }
}

final class HubTransport {
    struct Configuration {
        let url: URL
        let deviceId, deviceName, appId, appName: String
    }

    enum State { case stopped, handshaking, connected, retrying, incompatible }
    enum Failure: Error { case unsupportedPlatform, staleConnection, invalidConfiguration }
    final class Connection {
        let generation: Any
        fileprivate init(_ generation: Any) { self.generation = generation }
    }
    typealias Receiver = (HubProtocol.Frame, Connection) -> Void

    // One instance identity per process. Connection handles are unique even when a
    // restarted Hub assigns the same numeric generation as its predecessor.
    private static let instanceId = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    private let configuration: Configuration
    private let available: () -> Bool
    private let dial: (URL) -> HubSocket
    private let retry: (@escaping () -> Void) -> Void
    private let opened: (Connection) -> Void
    private let closed: (Connection) -> Void
    private let receiver: Receiver
    // Serializes socket ownership, frame admission and lifecycle transitions.
    private let lock = NSLock()
    private var socket: HubSocket?
    private var phase = State.stopped
    private var current: Connection?
    private var attemptID: UUID?

    var state: State { locked { phase } }
    var connection: Connection? { locked { current } }

    convenience init(configuration: Configuration, opened: @escaping (Connection) -> Void = { _ in },
                     closed: @escaping (Connection) -> Void = { _ in }, receive: @escaping Receiver) {
        self.init(configuration: configuration, available: {
            if #available(iOS 13.0, macOS 10.15, *) { return true }
            return false
        }, dial: { url in
            if #available(iOS 13.0, macOS 10.15, *) { return FoundationHubSocket(url: url) }
            preconditionFailure("start checked WebSocket availability")
        }, retry: { work in DispatchQueue.global().asyncAfter(deadline: .now() + 1, execute: work) },
        opened: opened, closed: closed, receive: receive)
    }

    init(configuration: Configuration, available: @escaping () -> Bool, dial: @escaping (URL) -> HubSocket,
         retry: @escaping (@escaping () -> Void) -> Void, opened: @escaping (Connection) -> Void = { _ in },
         closed: @escaping (Connection) -> Void = { _ in }, receive: @escaping Receiver) {
        self.configuration = configuration
        self.available = available
        self.dial = dial
        self.retry = retry
        self.opened = opened
        self.closed = closed
        self.receiver = receive
    }

    deinit { socket?.close() }

    private func locked<T>(_ body: () throws -> T) rethrows -> T {
        lock.lock()
        defer { lock.unlock() }
        return try body()
    }

    func start() throws {
        let ticket = UUID()
        let previous = locked { () -> State? in
            guard phase == .stopped || phase == .incompatible else { return nil }
            let previous = phase
            phase = .handshaking
            attemptID = ticket
            return previous
        }
        guard let previous = previous else { return }
        do {
            guard available() else { throw Failure.unsupportedPlatform }
            guard let scheme = configuration.url.scheme?.lowercased(), ["ws", "wss"].contains(scheme),
                  configuration.url.host?.isEmpty == false else { throw Failure.invalidConfiguration }
            let hello = try HubProtocol.encode(["type": "hello", "hubProtocol": 2, "instanceId": Self.instanceId,
                "deviceId": configuration.deviceId, "deviceName": configuration.deviceName,
                "appId": configuration.appId, "appName": configuration.appName])
            connect(ticket, hello, from: .handshaking)
        } catch {
            let active = locked { () -> Bool in
                guard attemptID == ticket else { return false }
                attemptID = nil
                phase = previous
                return true
            }
            if active { throw error }
        }
    }

    func stop() {
        let cleanup = locked { () -> () -> Void in
            phase = .stopped
            attemptID = nil
            return detachLocked()
        }
        cleanup()
    }

    private func detachLocked() -> () -> Void {
        let peer = socket
        let previous = current
        socket = nil
        current = nil
        return { [closed] in
            peer?.close()
            if let previous = previous { closed(previous) }
        }
    }

    private var hello = ""
    private func connect(_ ticket: UUID, _ hello: String, from expected: State) {
        let active = locked { () -> Bool in
            guard attemptID == ticket, phase == expected else { return false }
            phase = .handshaking
            self.hello = hello
            return true
        }
        guard active else { return }
        let peer = dial(configuration.url)
        let installed = locked { () -> Bool in
            guard attemptID == ticket else { return false }
            socket = peer
            attemptID = nil
            return true
        }
        guard installed else {
            peer.close()
            return
        }
        peer.send(hello) { [weak self, weak peer] error in
            guard let self = self, let peer = peer else { return }
            if let error = error { self.fail(peer, error) }
            else { self.read(peer) }
        }
    }

    func invalidate(_ connection: Connection) {
        if let peer = locked({ current === connection ? socket : nil }) {
            fail(peer, HubProtocolError.invalidFrame)
        }
    }

    private func fail(_ peer: HubSocket, _ error: Error) {
        let action = locked { () -> (() -> Void)? in
            guard socket === peer else { return nil }
            let cleanup = detachLocked()
            if error as? HubProtocolError == .protocolIncompatible {
                phase = .incompatible
                return cleanup
            }
            phase = .retrying
            let ticket = UUID()
            attemptID = ticket
            let retryHello = hello
            return { [weak self] in
                cleanup()
                self?.retry { [weak self] in self?.connect(ticket, retryHello, from: .retrying) }
            }
        }
        action?()
    }

    private func read(_ peer: HubSocket) {
        guard locked({ socket === peer }) else { return }
        peer.receive { [weak self, weak peer] result in
            guard let self = self, let peer = peer else { return }
            do {
                let frame = try HubProtocol.decode(result.get())
                let deliver = try self.locked { () throws -> (() -> Void)? in
                    guard self.socket === peer else { return nil }
                    guard frame["instanceId"] as? String == Self.instanceId, let generation = frame["generation"]
                    else { throw HubProtocolError.invalidFrame }
                    if let current = self.current {
                        guard ["snapshot", "request", "subscribe", "unsubscribe"].contains(frame["type"] as? String ?? ""),
                              try self.matches(generation, current.generation) else { throw HubProtocolError.invalidFrame }
                        return { self.receiver(frame, current) }
                    }
                    guard frame["type"] as? String == "welcome" else { throw HubProtocolError.invalidFrame }
                    let connection = Connection(generation)
                    self.current = connection
                    self.phase = .connected
                    return { self.opened(connection) }
                }
                deliver?()
                self.read(peer)
            } catch { self.fail(peer, error) }
        }
    }

    private func matches(_ lhs: Any, _ rhs: Any) throws -> Bool {
        if let a = lhs as? NSNumber, let b = rhs as? NSNumber { return a == b }
        guard lhs is HubLargeInteger, rhs is HubLargeInteger else { return false }
        // The codec owns the exact digits of integers wider than UInt64. Get
        // their lossless representation without converting to floating point.
        func digits(_ generation: Any) throws -> Substring {
            let wire = try HubProtocol.encode(["type": "welcome", "hubProtocol": 2,
                                               "instanceId": Self.instanceId, "generation": generation])
            guard let field = wire.range(of: #""generation":"#) else { throw HubProtocolError.invalidFrame }
            let value = wire[field.upperBound...].prefix(while: { $0.isNumber })
            guard !value.isEmpty else { throw HubProtocolError.invalidFrame }
            return value
        }
        return try digits(lhs) == digits(rhs)
    }

    /// A late result carries its original connection handle. Sending never queues
    /// data for a later connection, including after an unknown write outcome.
    func send(_ payload: HubProtocol.Frame, on connection: Connection,
              completion: @escaping (Error?) -> Void = { _ in }) throws {
        let peer = try locked { () throws -> HubSocket in
            guard current === connection, let peer = socket else { throw Failure.staleConnection }
            return peer
        }
        guard ["snapshotResult", "response", "subscribed", "event", "subscriptionEnd", "capabilitiesChanged"]
            .contains(payload["type"] as? String ?? "") else { throw HubProtocolError.invalidFrame }
        var frame = payload
        frame["hubProtocol"] = 2
        frame["instanceId"] = Self.instanceId
        frame["generation"] = connection.generation
        peer.send(try HubProtocol.encode(frame)) { [weak self, weak peer] error in
            if let error = error, let peer = peer { self?.fail(peer, error) }
            completion(error)
        }
    }
}
