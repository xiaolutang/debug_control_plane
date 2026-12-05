import XCTest

final class SharedEngineHostTests: XCTestCase {
    private final class Engine {
        let label: String
        init(_ name: String, _ id: Int) { label = "\(name)\(id)" }
    }

    func testAttachmentOwnershipAndIndependentOperations() throws {
        var events: [String] = []
        weak var oldA: Engine?
        weak var newA: Engine?
        weak var b: Engine?
        func record(_ operation: String, _ instance: Engine) {
            let expected = [oldA, b, newA].compactMap { $0 }.first { $0.label == instance.label }
            XCTAssertTrue(instance === expected)
            events.append("\(operation) \(instance.label)")
        }
        let host = SharedEngineHost(create: { name, id in
            let instance = Engine(name, id)
            events.append("create \(instance.label)")
            switch instance.label {
            case "A1": oldA = instance
            case "A2": newA = instance
            case "B1": b = instance
            default: XCTFail("Unexpected creation \(instance.label)")
            }
            return instance
        }, detach: { record("detach", $0) }, confirm: { record("confirm", $0) })

        func run(_ operation: SharedEngineCommand.Operation, _ engine: String, _ id: Int? = nil,
                 error: SharedEngineReply.Failure? = nil) {
            let reply = host.handle(SharedEngineCommand(operation: operation, engine: engine, attachment: id))
            XCTAssertEqual(reply.error, error)
        }
        run(.create, "A")
        run(.create, "B")
        run(.create, "C", error: .unknownEngine)
        run(.create, "A", error: .alreadyCreated)
        run(.confirmTerminated, "A", 1, error: .notDetached)
        run(.detach, "A", 2, error: .unknownAttachment)
        run(.detach, "A", 1)
        XCTAssertNotNil(oldA)
        run(.detach, "B", 1)
        run(.create, "A")
        run(.detach, "A", 1, error: .alreadyDetached)
        XCTAssertNotNil(oldA)
        XCTAssertNotNil(newA)
        run(.confirmTerminated, "A", 1)
        XCTAssertNil(oldA)
        run(.confirmTerminated, "A", 1, error: .unknownAttachment)
        XCTAssertNotNil(newA)
        XCTAssertNotNil(b)
        run(.detach, "A", 2)
        run(.confirmTerminated, "B", 1)
        XCTAssertNil(b)
        run(.confirmTerminated, "A", 2)
        XCTAssertNil(newA)
        XCTAssertEqual(events, ["create A1", "create B1", "detach A1", "detach B1",
                                "create A2", "confirm A1", "detach A2", "confirm B1", "confirm A2"])
    }

    func testCommandReplyWireExchange() throws {
        // Standalone XCTest uses a one-command sample. The cross-language runner
        // supplies the entire Dart sequence and checks every exported reply.
        let wire = ProcessInfo.processInfo.environment["SHARED_ENGINE_COMMANDS"] ??
            #"[{"operation":"create","engine":"A"}]"#
        let commands = try JSONDecoder().decode([SharedEngineCommand].self, from: Data(wire.utf8))
        let host = SharedEngineHost(create: Engine.init, detach: { _ in }, confirm: { _ in })
        let replies = commands.map(host.handle)
        XCTAssertEqual(replies.first?.attachment, 1)
        let data = try JSONEncoder().encode(replies)
        let attachment = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
        attachment.name = "shared-engine-replies"
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
