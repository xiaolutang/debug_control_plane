package com.pantas.debug.controlplane.flutter

/**
 * FF001-1: channel protocol constants (Kotlin side).
 *
 * The shared wire family MUST stay string-identical with the Dart side
 * `lib/src/channel_protocol.dart` (verified by ChannelProtocolAlignmentTest
 * on both sides). The AUTH_* / AUTH_POLICY_* legacy family below is
 * Kotlin-only since R008-BF021 removed the Dart-side authorization API —
 * it survives as the explicit rejection path for old Dart binaries and is
 * excluded from the reciprocal alignment assertions.
 * Wire truth source: repo-root PROTOCOL.md (HTTP/SSE layer) + this pair
 * (channel layer).
 *
 * ⚠️ Zero business dependencies: this module may import `io.flutter.*`
 * (the plugin itself needs it) and `com.pantas.debug.controlplane.*`
 * (the Kotlin core) — nothing else.
 */
object ChannelProtocol {
    /** MethodChannel name. */
    const val METHOD_CHANNEL = "debug_control_plane/method"

    /** EventChannel name (default OFF — YAGNI, contract reserved). */
    const val EVENT_CHANNEL = "debug_control_plane/event"

    // -----------------------------------------------------------------------
    // Dart -> native forward methods (7)
    // -----------------------------------------------------------------------

    /**
     * Start the native plane. args `{address, port, appMeta?}` -> `{uri}`.
     * The authorization policy argument was removed with the Dart API
     * (R008-BF021); see [AUTH_POLICY] below for the legacy-host rejection.
     */
    const val PLANE_START = "plane.start"

    /** Stop the native plane. args `{}` -> null. */
    const val PLANE_STOP = "plane.stop"

    /**
     * Register a capability. args `{capId, resources: [Decl], commands:
     * [Decl]}`. Decl `path` is a JSON **array** (PROTOCOL.md §2.3 pitfall).
     * Duplicate id -> PlatformException code [ERROR_DUPLICATE].
     */
    const val CAPABILITY_REGISTER = "capability.register"

    /** Unregister a capability. args `{capId}` -> null. */
    const val CAPABILITY_UNREGISTER = "capability.unregister"

    /**
     * Events upstream (per-frame Dart -> native). args `{capId, event:
     * {type, payload}}`. The sequence is assigned natively (§3.1); Dart-side
     * sequence values are discarded.
     */
    const val EVENTS_EMIT = "events.emit"

    /**
     * State snapshot push (design §3.2.4: cached snapshot + Dart push, no
     * runBlocking). args `{capId, state: Map}` -> null.
     */
    const val CAPABILITY_STATE_UPDATE = "capability.state.update"

    /**
     * Dart fills in the reverse-invoke result. args `{reqId, result | error:
     * {statusCode, code, message}}` -> null.
     */
    const val CAPABILITY_INVOKE_RESULT = "capability.invoke.result"

    // R008-BF021: the Dart-side auth wire family was deleted. These forward
    // method names are Kotlin-only now — a legacy Dart binary calling them
    // lands in the plugin's notImplemented branch (explicit failure, never a
    // silent fallback). Kept for wire-history clarity and JVM test consumers.
    /** Legacy: approve a pending debug authorization request (removed Dart-side). */
    const val AUTH_APPROVE = "auth.approve"

    /** Legacy: deny a pending debug authorization request (removed Dart-side). */
    const val AUTH_DENY = "auth.deny"

    /** Legacy: revoke an authorized debug token (removed Dart-side). */
    const val AUTH_REVOKE = "auth.revoke"

    /** Legacy: query debug authorization status (removed Dart-side). */
    const val AUTH_STATUS = "auth.status"

    // -----------------------------------------------------------------------
    // native -> Dart reverse invokes
    // -----------------------------------------------------------------------

    /**
     * Reverse invoke (handlers live on the Dart side — closures don't cross
     * the channel). args `{reqId, capId, routeKind, routeIndex, pathParams,
     * body}`. [routeIndex] locates the handler by registration-list index
     * (no second path-string match). Timeout 30s -> 500 internal_error (B4).
     */
    const val CAPABILITY_INVOKE = "capability.invoke"

    /**
     * Legacy: ask Dart/host UI to handle a pending debug authorization
     * request. The native side stopped emitting it in R008-BF015 and the
     * Dart handler was removed in R008-BF021 — kept Kotlin-only for wire
     * history (a stale native binary's call now fails loudly).
     */
    const val AUTH_REQUEST = "auth.request"

    /** Rare native-side state pull. args `{reqId, capId}`. */
    const val CAPABILITY_STATE_PULL = "capability.state.pull"

    /** Fill-in method name for [CAPABILITY_STATE_PULL]. */
    const val CAPABILITY_STATE_RESULT = "capability.state.result"

    // R008 hub and two-phase capability lifecycle wire contract.
    const val PLANE_START_HUB = "plane.startHub"
    const val PLANE_STOP_HUB = "plane.stopHub"
    const val ENGINE_DESCRIBE = "engine.describe"
    const val PLANE_HUB_STATE = "plane.hubState"
    const val PLANE_HUB_STATE_CHANGED = "plane.hubStateChanged"
    const val CAPABILITY_RESOLVE_OR_ABORT = "capability.resolveOrAbort"
    const val CAPABILITY_CLOSE_BEGIN = "capability.closeBegin"
    const val CAPABILITY_CLOSE_AWAIT = "capability.closeAwait"
    const val REGISTRATION_ID = "registrationId"
    const val ENGINE_EPOCH = "engineEpoch"
    const val OPERATION_ID = "operationId"
    const val GENERATION = "generation"
    const val EVENT_TOKEN = "eventToken"
    const val INVOCATION_ID = "invocationId"
    const val CLOSE_ID = "closeId"
    const val HUB_URL = "hubUrl"
    const val DEVICE_ID = "deviceId"
    const val DEVICE_NAME = "deviceName"
    const val APP_ID = "appId"
    const val APP_NAME = "appName"
    const val REGISTRATION_COMMITTED = "committed"
    const val REGISTRATION_ABORTED = "aborted"
    const val REGISTRATION_INDETERMINATE = "indeterminate"
    const val ERROR_REGISTRATION_LIMIT = "registration_limit"
    const val ERROR_SCOPE_CLOSE_REENTRANT = "scope_close_reentrant"

    // -----------------------------------------------------------------------
    // routeKind literals
    // -----------------------------------------------------------------------

    const val ROUTE_KIND_RESOURCE = "resource"
    const val ROUTE_KIND_COMMAND = "command"

    // -----------------------------------------------------------------------
    // PlatformException codes
    // -----------------------------------------------------------------------

    /** Duplicate registration (mirrors Dart StateError / Kotlin require). */
    const val ERROR_DUPLICATE = "duplicate"

    /**
     * R006-BF001: invalid channel argument value (e.g. an unknown authPolicy).
     * Fail-fast — the plane is NOT started, no silent default fallback (D5).
     */
    const val ERROR_INVALID_ARGUMENTS = "invalid_arguments"

    /**
     * R008-BF015: the native authorization implementation was removed. Any
     * plane.start call still carrying the authorization policy argument
     * fails fast with this code before the plane mounts. Since R008-BF021
     * the Dart API no longer sends that argument — this rejection path now
     * guards against OLD Dart binaries only (explicit failure instead of a
     * silent policy switch, per the S03 migration matrix). The Dart-side
     * mirror constant is intentionally NOT reintroduced (zero consumers).
     */
    const val ERROR_UNSUPPORTED_AUTH_POLICY = "unsupported_auth_policy"

    // -----------------------------------------------------------------------
    // Legacy auth policy (R006) — Kotlin-only since R008-BF021
    // -----------------------------------------------------------------------

    /**
     * Legacy optional `plane.start` argument name (removed from the Dart API
     * in R008-BF021). Its presence in a plane.start payload now selects the
     * [ERROR_UNSUPPORTED_AUTH_POLICY] rejection branch; the plane never
     * mounts with an auth gate.
     */
    const val AUTH_POLICY = "authPolicy"

    /** Legacy default policy wire value (pre-BF015 host-mediated approve/deny flow). */
    const val AUTH_POLICY_DEFAULT = "default"

    /** Legacy auto policy wire value (R006 autoApprove). */
    const val AUTH_POLICY_AUTO = "auto"

    /** Legacy none policy wire value (null auth manager). */
    const val AUTH_POLICY_NONE = "none"

    /** Legal [AUTH_POLICY] wire values (recognized before rejection). */
    val AUTH_POLICY_VALUES = setOf(AUTH_POLICY_DEFAULT, AUTH_POLICY_AUTO, AUTH_POLICY_NONE)

    /** Unknown capability id. */
    const val ERROR_NOT_REGISTERED = "not_registered"

    /** Bind failure (FF002-3 maps this to Dart SocketException code 98). */
    const val ERROR_BIND_FAILED = "bind_failed"

    /** Reverse-invoke timeout (B4): 30s withTimeout -> 500 internal_error. */
    const val INVOKE_TIMEOUT_MS = 30_000L
}
