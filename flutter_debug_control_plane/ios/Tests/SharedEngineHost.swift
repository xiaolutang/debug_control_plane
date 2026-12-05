import Foundation

struct SharedEngineCommand: Codable {
    enum Operation: String, Codable { case create, detach, confirmTerminated }
    let operation: Operation
    let engine: String
    var attachment: Int? = nil
}

struct SharedEngineReply: Codable {
    enum Failure: String, Codable {
        case unknownEngine, unexpectedAttachment, alreadyCreated, unknownAttachment, alreadyDetached, notDetached
    }
    let operation: SharedEngineCommand.Operation
    let engine: String
    let attachment: Int?
    let error: Failure?
}

// Each create returns a new attachment number scoped to the engine name.
// Detached instances stay strongly referenced until their own confirmation.
final class SharedEngineHost<Instance: AnyObject> {
    private let create: (String, Int) -> Instance
    private let detach: (Instance) -> Void
    private let confirm: (Instance) -> Void
    private var lastAttachment: [String: Int] = [:]
    private var active: [String: Int] = [:]
    private var instances: [String: [Int: Instance]] = [:]

    init(create: @escaping (String, Int) -> Instance,
         detach: @escaping (Instance) -> Void, confirm: @escaping (Instance) -> Void) {
        self.create = create
        self.detach = detach
        self.confirm = confirm
    }

    func handle(_ command: SharedEngineCommand) -> SharedEngineReply {
        let engine = command.engine
        func reply(_ error: SharedEngineReply.Failure? = nil, attachment: Int? = nil) -> SharedEngineReply {
            SharedEngineReply(operation: command.operation, engine: engine,
                              attachment: attachment ?? command.attachment, error: error)
        }
        guard engine == "A" || engine == "B" else { return reply(.unknownEngine) }
        if command.operation == .create {
            guard command.attachment == nil else { return reply(.unexpectedAttachment) }
            guard active[engine] == nil else { return reply(.alreadyCreated) }
            let id = (lastAttachment[engine] ?? 0) + 1
            instances[engine, default: [:]][id] = create(engine, id)
            lastAttachment[engine] = id
            active[engine] = id
            return reply(attachment: id)
        }
        guard let id = command.attachment, let instance = instances[engine]?[id] else {
            return reply(.unknownAttachment)
        }
        if command.operation == .detach {
            guard active[engine] == id else { return reply(.alreadyDetached) }
            detach(instance)
            active[engine] = nil
        } else {
            guard active[engine] != id else { return reply(.notDetached) }
            confirm(instance)
            instances[engine]?[id] = nil
        }
        return reply()
    }
}
