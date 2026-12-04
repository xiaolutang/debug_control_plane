import Foundation

enum HubProtocolError: String, Error {
    case invalidFrame = "invalid_frame"
    case protocolIncompatible = "protocol_incompatible"
}

/// Integers outside Foundation's native integer range retain their wire precision.
struct HubLargeInteger {
    fileprivate let digits: String
}

enum HubProtocol {
    typealias Frame = [String: Any]
    static let maxFrameBytes = 1024 * 1024

    private static let fields: [String: Set<String>] = [
        "hello": ["deviceId", "deviceName", "appId", "appName"],
        "welcome": [], "request": ["requestId", "method", "segments", "headers", "body"],
        "response": ["requestId", "status", "body"], "snapshot": ["requestId"],
        "snapshotResult": ["requestId", "registryRevision", "capabilities"],
        "subscribe": ["subscriptionId", "eventTypes"], "subscribed": ["subscriptionId"],
        "event": ["subscriptionId", "payload"], "unsubscribe": ["subscriptionId"],
        "subscriptionEnd": ["subscriptionId", "reason"], "capabilitiesChanged": ["registryRevision"]
    ]

    static func decode(_ text: String, maxFrameBytes: Int = HubProtocol.maxFrameBytes) throws -> Frame {
        guard maxFrameBytes > 0, text.utf8.count <= maxFrameBytes else { throw HubProtocolError.invalidFrame }
        var reader = JSONReader(text)
        guard let object = try reader.readDocument() as? NSDictionary else { throw HubProtocolError.invalidFrame }
        // Only the fixed ASCII envelope uses Swift String keys. JSON payload
        // objects use NSString equality, preserving distinct Unicode spellings.
        var frame = Frame()
        for (key, value) in object {
            guard let key = key as? String else { throw HubProtocolError.invalidFrame }
            frame[key] = value
        }
        try validate(frame)
        return frame
    }

    static func encode(_ frame: Frame, maxFrameBytes: Int = HubProtocol.maxFrameBytes) throws -> String {
        guard maxFrameBytes > 0 else { throw HubProtocolError.invalidFrame }
        // Validate all JSON values (including nested keys) before classifying the version.
        var text = ""
        try write(frame, to: &text, depth: 0)
        try validate(frame)
        guard text.utf8.count <= maxFrameBytes else { throw HubProtocolError.invalidFrame }
        return text
    }

    private static func integer(_ value: Any?) -> String? {
        if let large = value as? HubLargeInteger { return large.digits }
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              !["f", "d"].contains(String(cString: number.objCType)) else { return nil }
        return number.stringValue
    }

    private static func validate(_ frame: Frame) throws {
        let error = HubProtocolError.invalidFrame
        guard let version = integer(frame["hubProtocol"]) else { throw error }
        guard version == "2" else { throw HubProtocolError.protocolIncompatible }
        guard let type = frame["type"] as? String, let specific = fields[type] else { throw error }
        var required = specific.union(["type", "hubProtocol", "instanceId"])
        if type != "hello" { required.insert("generation") }
        guard Set(frame.keys) == required, let id = frame["instanceId"] as? String,
              id.utf8.count == 32, id.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { throw error }
        for key in ["deviceId", "deviceName", "appId", "appName", "requestId", "subscriptionId", "reason"] where required.contains(key) {
            guard let text = frame[key] as? String, !text.isEmpty else { throw error }
        }
        if required.contains("generation") {
            guard let n = integer(frame["generation"]), n != "0", !n.hasPrefix("-") else { throw error }
        }
        if required.contains("registryRevision") {
            guard let digits = integer(frame["registryRevision"]), let n = UInt64(digits), n <= 9007199254740991 else { throw error }
        }
        if type == "response", integer(frame["status"]) == nil { throw error }
        if type == "request" {
            guard let method = frame["method"] as? String, ["GET", "POST"].contains(method),
                  frame["segments"] is [String], let headers = frame["headers"] as? NSDictionary,
                  headers.allValues.allSatisfy({ $0 is String }) else { throw error }
        }
        if type == "subscribe", !(frame["eventTypes"] is [String]) { throw error }
        if type == "snapshotResult" {
            guard let capabilities = frame["capabilities"] as? [Frame] else { throw error }
            for capability in capabilities { try validateCapability(capability) }
        }
    }

    private static func validateCapability(_ capability: Frame) throws {
        let error = HubProtocolError.invalidFrame
        guard let id = capability["id"] as? String, !id.isEmpty else { throw error }
        if let scope = capability["scope"] {
            guard let scope = scope as? String, ["app", "page"].contains(scope) else { throw error }
            if scope == "page", (capability["pageId"] as? String ?? "").isEmpty { throw error }
        }
        for key in ["description", "pageId", "pageName"] where capability[key] != nil {
            guard capability[key] is String else { throw error }
        }
        if let revision = capability["scopeRevision"] {
            guard let n = integer(revision), !n.hasPrefix("-") else { throw error }
        }
        for key in ["resources", "commands"] {
            guard let routes = capability[key] as? [Frame] else { throw error }
            for route in routes {
                guard route["method"] is String, route["path"] is [String],
                      route["description"] == nil || route["description"] is String else { throw error }
            }
        }
    }

    private static func write(_ value: Any, to text: inout String, depth: Int) throws {
        let error = HubProtocolError.invalidFrame
        guard depth < 512 else { throw error }
        switch value {
        case let string as NSString:
            guard string.data(using: String.Encoding.utf8.rawValue, allowLossyConversion: false) != nil,
                  let data = try? JSONSerialization.data(withJSONObject: string, options: [.fragmentsAllowed, .withoutEscapingSlashes]) else { throw error }
            text += String(decoding: data, as: UTF8.self)
        case let number as NSNumber:
            if CFGetTypeID(number) == CFBooleanGetTypeID() {
                text += number.boolValue ? "true" : "false"
            } else {
                guard number.doubleValue.isFinite else { throw error }
                if let decimal = number as? NSDecimalNumber {
                    let digits = decimal.stringValue
                    text += digits
                    if !digits.contains("."), !digits.lowercased().contains("e") { text += ".0" }
                } else if let digits = integer(number) {
                    text += digits
                } else {
                    // Widen Float exactly. Swift prints enough digits to recover
                    // the original binary value, including signed zero.
                    text += String(number.doubleValue)
                }
            }
        case let large as HubLargeInteger: text += large.digits
        case is NSNull: text += "null"
        case let items as [Any]:
            text += "["
            for (i, item) in items.enumerated() {
                if i != 0 { text += "," }
                try write(item, to: &text, depth: depth + 1)
            }
            text += "]"
        case let object as NSDictionary:
            text += "{"
            for (i, pair) in object.enumerated() {
                guard pair.key is NSString else { throw error }
                if i != 0 { text += "," }
                try write(pair.key, to: &text, depth: depth + 1)
                text += ":"
                try write(pair.value, to: &text, depth: depth + 1)
            }
            text += "}"
        default: throw error
        }
    }
}

/// Foundation object decoders collapse duplicate members. Read container boundaries
/// explicitly and delegate string unescaping to Foundation.
private struct JSONReader {
    private static let numberGrammar = try! NSRegularExpression(
        pattern: #"\A-?(?:0|[1-9][0-9]*+)(?:\.[0-9]++)?(?:[eE][+-]?[0-9]++)?\z"#
    )

    let bytes: [UInt8]
    var index = 0
    private let error = HubProtocolError.invalidFrame

    init(_ text: String) { bytes = Array(text.utf8) }

    private mutating func whitespace() {
        while index < bytes.count, [9, 10, 13, 32].contains(bytes[index]) { index += 1 }
    }

    private mutating func take(_ byte: UInt8) -> Bool {
        whitespace()
        guard index < bytes.count, bytes[index] == byte else { return false }
        index += 1
        return true
    }

    mutating func readDocument() throws -> Any {
        let value = try read(depth: 0)
        whitespace()
        guard index == bytes.count else { throw error }
        return value
    }

    private mutating func read(depth: Int) throws -> Any {
        guard depth < 512 else { throw error }
        if take(123) { // {
            let object = NSMutableDictionary()
            if take(125) { return object }
            repeat {
                let key = try string() as NSString
                guard object[key] == nil, take(58) else { throw error }
                object[key] = try read(depth: depth + 1)
            } while take(44)
            guard take(125) else { throw error }
            return object
        }
        if take(91) { // [
            var items = [Any]()
            if take(93) { return items }
            repeat { items.append(try read(depth: depth + 1)) } while take(44)
            guard take(93) else { throw error }
            return items
        }
        guard index < bytes.count else { throw error }
        if bytes[index] == 34 { return try string() }
        let start = index
        while index < bytes.count, ![9, 10, 13, 32, 44, 93, 125].contains(bytes[index]) { index += 1 }
        let token = String(decoding: bytes[start..<index], as: UTF8.self)
        switch token {
        case "true": return true
        case "false": return false
        case "null": return NSNull()
        default:
            guard Self.numberGrammar.firstMatch(in: token, range: NSRange(token.startIndex..., in: token)) != nil else { throw error }
            if token.contains(".") || token.contains("e") || token.contains("E") {
                guard let n = Double(token), n.isFinite else { throw error }
                return n
            }
            if let n = Int64(token) { return n }
            if let n = UInt64(token) { return n }
            return HubLargeInteger(digits: token)
        }
    }

    private mutating func string() throws -> String {
        guard take(34) else { throw error }
        let start = index - 1
        while index < bytes.count {
            let byte = bytes[index]
            index += 1
            if byte == 92, index < bytes.count { index += 1 }
            if byte == 34 {
                guard let string = try? JSONDecoder().decode(String.self, from: Data(bytes[start..<index])) else { throw error }
                return string
            }
        }
        throw error
    }
}
