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
    private let receiver: Receiver
    // Serializes socket ownership, frame admission and lifecycle transitions.
    private let lock = NSRecursiveLock()
    private var socket: HubSocket?
    private var phase = State.stopped
    private var current: Connection?
    private var retryID: UUID?

    var state: State { locked { phase } }
    var connection: Connection? { locked { current } }

    convenience init(configuration: Configuration, receive: @escaping Receiver) {
        self.init(configuration: configuration, available: {
            if #available(iOS 13.0, macOS 10.15, *) { return true }
            return false
        }, dial: { url in
            if #available(iOS 13.0, macOS 10.15, *) { return FoundationHubSocket(url: url) }
            preconditionFailure("start checked WebSocket availability")
        }, retry: { work in DispatchQueue.global().asyncAfter(deadline: .now() + 1, execute: work) },
        receive: receive)
    }

    init(configuration: Configuration, available: @escaping () -> Bool, dial: @escaping (URL) -> HubSocket,
         retry: @escaping (@escaping () -> Void) -> Void, receive: @escaping Receiver) {
        self.configuration = configuration
        self.available = available
        self.dial = dial
        self.retry = retry
        self.receiver = receive
    }

    deinit { socket?.close() }

    private func locked<T>(_ body: () throws -> T) rethrows -> T {
        lock.lock()
        defer { lock.unlock() }
        return try body()
    }

    func start() throws {
        try locked {
            guard phase == .stopped || phase == .incompatible else { return }
            guard available() else { throw Failure.unsupportedPlatform }
            guard let scheme = configuration.url.scheme?.lowercased(), ["ws", "wss"].contains(scheme),
                  configuration.url.host?.isEmpty == false else { throw Failure.invalidConfiguration }
            let hello = try HubProtocol.encode(["type": "hello", "hubProtocol": 2, "instanceId": Self.instanceId,
                "deviceId": configuration.deviceId, "deviceName": configuration.deviceName,
                "appId": configuration.appId, "appName": configuration.appName])
            connect(hello)
        }
    }

    func stop() {
        locked {
            phase = .stopped
            retryID = nil
            disconnect()
        }
    }

    private func disconnect() {
        let old = socket
        socket = nil
        current = nil
        old?.close()
    }

    private var hello: String = ""
    private func connect(_ hello: String) {
        self.hello = hello
        phase = .handshaking
        let peer = dial(configuration.url)
        socket = peer
        peer.send(hello) { [weak self, weak peer] error in
            guard let self = self, let peer = peer else { return }
            if let error = error {
                self.locked { if self.socket === peer { self.failed(error) } }
            } else {
                self.read(peer)
            }
        }
    }

    private func failed(_ error: Error) {
        disconnect()
        if error as? HubProtocolError == .protocolIncompatible {
            phase = .incompatible
            return
        }
        phase = .retrying
        let ticket = UUID()
        retryID = ticket
        retry { [weak self] in
            self?.locked {
                guard let self = self, self.retryID == ticket else { return }
                self.retryID = nil
                self.connect(self.hello)
            }
        }
    }

    private func read(_ peer: HubSocket) {
        guard locked({ socket === peer }) else { return }
        peer.receive { [weak self, weak peer] result in
            guard let self = self, let peer = peer else { return }
            let delivery = self.locked { () -> (HubProtocol.Frame, Connection)? in
                guard self.socket === peer else { return nil }
                do {
                    let frame = try HubProtocol.decode(result.get())
                    guard frame["instanceId"] as? String == Self.instanceId, let generation = frame["generation"]
                    else { throw HubProtocolError.invalidFrame }
                    if let current = self.current {
                        guard ["snapshot", "request", "subscribe", "unsubscribe"].contains(frame["type"] as? String ?? ""),
                              try self.matches(generation, current.generation) else { throw HubProtocolError.invalidFrame }
                        // Admission is linearized here. stop invalidates this handle
                        // immediately, even if the admitted receiver is still running.
                        return (frame, current)
                    }
                    guard frame["type"] as? String == "welcome" else { throw HubProtocolError.invalidFrame }
                    self.current = Connection(generation)
                    self.phase = .connected
                } catch { self.failed(error) }
                return nil
            }
            if let (frame, connection) = delivery { self.receiver(frame, connection) }
            self.read(peer)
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
    func send(_ payload: HubProtocol.Frame, on connection: Connection) throws {
        try locked {
            guard current === connection, let peer = socket else { throw Failure.staleConnection }
            guard ["snapshotResult", "response", "subscribed", "event", "subscriptionEnd", "capabilitiesChanged"]
                .contains(payload["type"] as? String ?? "") else { throw HubProtocolError.invalidFrame }
            var frame = payload
            frame["hubProtocol"] = 2
            frame["instanceId"] = Self.instanceId
            frame["generation"] = connection.generation
            peer.send(try HubProtocol.encode(frame)) { [weak self, weak peer] error in
                guard let self = self, let peer = peer, let error = error else { return }
                self.locked { if self.socket === peer { self.failed(error) } }
            }
        }
    }
}
