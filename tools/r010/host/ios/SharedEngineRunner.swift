import Flutter
import flutter_debug_control_plane

private final class RunningAttachment {
    let engine: FlutterEngine
    let plugin: DebugControlPlaneFlutterPlugin
    let identity: String
    var ready: FlutterResult?
    var isolate: String?

    init(_ label: String, _ attachment: Int) {
        identity = "\(label)/\(attachment)"
        engine = FlutterEngine(name: identity, project: nil, allowHeadlessExecution: true)
        precondition(engine.run(withEntrypoint: "engine\(label)"))
        GeneratedPluginRegistrant.register(with: engine)
        plugin = engine.valuePublished(byPlugin: "DebugControlPlaneFlutterPlugin") as! DebugControlPlaneFlutterPlugin
    }

    func log(_ stage: String) {
        NSLog("shared-engine pid=%d attachment=%@ epoch=%ld isolate=%@ stage=%@",
              ProcessInfo.processInfo.processIdentifier, identity, plugin.epoch, isolate ?? "pending", stage)
    }
}

private final class SharedEngineRunner {
    static let shared = SharedEngineRunner()
    private var attachments: [String: [Int: RunningAttachment]] = [:]
    private lazy var host = SharedEngineHost<RunningAttachment>(
        create: { [unowned self] label, id in
            let instance = RunningAttachment(label, id)
            self.attachments[label, default: [:]][id] = instance
            let channel = FlutterMethodChannel(name: "r010/worker", binaryMessenger: instance.engine.binaryMessenger)
            channel.setMethodCallHandler { [weak instance] call, reply in
                guard let instance = instance, call.method == "ready",
                      let args = call.arguments as? [String: Any], args["label"] as? String == label,
                      args["epoch"] as? Int == instance.plugin.epoch, let isolate = args["isolate"] as? String,
                      let result = instance.ready else {
                    reply(FlutterError(code: "invalid_worker", message: nil, details: nil))
                    return
                }
                instance.ready = nil
                instance.isolate = isolate
                instance.log("registered")
                reply(nil)
                result(["attachment": id, "label": label, "epoch": instance.plugin.epoch, "isolate": isolate])
            }
            return instance
        }, detach: { instance in
            instance.plugin.beginDetach()
            instance.log("beginDetach")
            instance.engine.destroyContext()
        }, confirm: { instance in
            instance.plugin.confirmExecutionEnvironmentTerminated(engineEpoch: instance.plugin.epoch)
            instance.log("confirmed")
        })

    func install(_ messenger: FlutterBinaryMessenger) {
        let channel = FlutterMethodChannel(name: "r010/host", binaryMessenger: messenger)
        channel.setMethodCallHandler { [unowned self] call, result in
            guard let op = SharedEngineCommand.Operation(rawValue: call.method),
                  let args = call.arguments as? [String: Any], let label = args["label"] as? String else {
                result(FlutterMethodNotImplemented)
                return
            }
            let attachment = args["attachment"] as? Int
            if op == .confirmTerminated {
                guard let id = attachment, let instance = self.attachments[label]?[id], let isolate = instance.isolate,
                      args["isolate"] as? String == isolate, args["epoch"] as? Int == instance.plugin.epoch else {
                    result(FlutterError(code: "wrong_exit_observation", message: nil, details: nil))
                    return
                }
            }
            let response = self.host.handle(.init(operation: op, engine: label, attachment: attachment))
            if let error = response.error {
                result(FlutterError(code: error.rawValue, message: nil, details: nil))
            } else if op == .create, let id = response.attachment {
                self.attachments[label]?[id]?.ready = result
            } else {
                if op == .confirmTerminated, let id = attachment { self.attachments[label]?[id] = nil }
                result(nil)
            }
        }
    }
}
