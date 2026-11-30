package com.pantas.debug.controlplane.flutter

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * FF001-1 mirror guard (Kotlin side): every Kotlin constant literal must be
 * present in the Dart side `lib/src/channel_protocol.dart` — the Dart side
 * runs the reciprocal test (`test/channel_protocol_alignment_test.dart`),
 * so drift in either direction fails CI.
 */
class ChannelProtocolAlignmentTest {

    private val dartSource = File("../lib/src/channel_protocol.dart").readLines().map { it.trim() }.toSet()

    private fun expectWire(kotlinValue: String, dartName: String, expected: String) {
        assertEquals(dartName, expected, kotlinValue)
        assertTrue(
            "Dart $dartName must declare '$expected'",
            "const String $dartName = '$expected';" in dartSource,
        )
    }

    @Test
    fun `channel names aligned`() {
        expectWire(ChannelProtocol.METHOD_CHANNEL, "kMethodChannel", "debug_control_plane/method")
        expectWire(ChannelProtocol.EVENT_CHANNEL, "kEventChannel", "debug_control_plane/event")
    }

    @Test
    fun `forward methods aligned`() {
        expectWire(ChannelProtocol.PLANE_START, "kMethodPlaneStart", "plane.start")
        expectWire(ChannelProtocol.PLANE_STOP, "kMethodPlaneStop", "plane.stop")
        expectWire(ChannelProtocol.CAPABILITY_REGISTER, "kMethodCapabilityRegister", "capability.register")
        expectWire(ChannelProtocol.CAPABILITY_UNREGISTER, "kMethodCapabilityUnregister", "capability.unregister")
        expectWire(ChannelProtocol.EVENTS_EMIT, "kMethodEventsEmit", "events.emit")
        expectWire(ChannelProtocol.CAPABILITY_STATE_UPDATE, "kMethodCapabilityStateUpdate", "capability.state.update")
        expectWire(ChannelProtocol.CAPABILITY_INVOKE_RESULT, "kMethodCapabilityInvokeResult", "capability.invoke.result")
        expectWire(ChannelProtocol.AUTH_APPROVE, "kMethodAuthApprove", "auth.approve")
        expectWire(ChannelProtocol.AUTH_DENY, "kMethodAuthDeny", "auth.deny")
        expectWire(ChannelProtocol.AUTH_REVOKE, "kMethodAuthRevoke", "auth.revoke")
        expectWire(ChannelProtocol.AUTH_STATUS, "kMethodAuthStatus", "auth.status")
    }

    @Test
    fun `reverse invokes aligned`() {
        expectWire(ChannelProtocol.CAPABILITY_INVOKE, "kMethodCapabilityInvoke", "capability.invoke")
        expectWire(ChannelProtocol.AUTH_REQUEST, "kMethodAuthRequest", "auth.request")
        expectWire(ChannelProtocol.CAPABILITY_STATE_PULL, "kMethodCapabilityStatePull", "capability.state.pull")
        expectWire(ChannelProtocol.CAPABILITY_STATE_RESULT, "kMethodCapabilityStateResult", "capability.state.result")
    }

    @Test
    fun `routeKind literals aligned`() {
        expectWire(ChannelProtocol.ROUTE_KIND_RESOURCE, "kRouteKindResource", "resource")
        expectWire(ChannelProtocol.ROUTE_KIND_COMMAND, "kRouteKindCommand", "command")
    }

    @Test
    fun `error codes aligned`() {
        expectWire(ChannelProtocol.ERROR_DUPLICATE, "kErrorCodeDuplicate", "duplicate")
        expectWire(ChannelProtocol.ERROR_NOT_REGISTERED, "kErrorCodeNotRegistered", "not_registered")
        expectWire(ChannelProtocol.ERROR_BIND_FAILED, "kErrorCodeBindFailed", "bind_failed")
    }

    @Test
    fun `hub lifecycle constants aligned`() {
        expectWire(ChannelProtocol.PLANE_START_HUB, "kMethodPlaneStartHub", "plane.startHub")
        expectWire(ChannelProtocol.PLANE_STOP_HUB, "kMethodPlaneStopHub", "plane.stopHub")
        expectWire(ChannelProtocol.ENGINE_DESCRIBE, "kMethodEngineDescribe", "engine.describe")
        expectWire(ChannelProtocol.PLANE_HUB_STATE, "kMethodPlaneHubState", "plane.hubState")
        expectWire(ChannelProtocol.PLANE_HUB_STATE_CHANGED, "kMethodPlaneHubStateChanged", "plane.hubStateChanged")
        expectWire(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT, "kMethodCapabilityResolveOrAbort", "capability.resolveOrAbort")
        expectWire(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, "kMethodCapabilityCloseBegin", "capability.closeBegin")
        expectWire(ChannelProtocol.CAPABILITY_CLOSE_AWAIT, "kMethodCapabilityCloseAwait", "capability.closeAwait")
        expectWire(ChannelProtocol.REGISTRATION_ID, "kRegistrationId", "registrationId")
        expectWire(ChannelProtocol.ENGINE_EPOCH, "kEngineEpoch", "engineEpoch")
        expectWire(ChannelProtocol.OPERATION_ID, "kOperationId", "operationId")
        expectWire(ChannelProtocol.GENERATION, "kGeneration", "generation")
        expectWire(ChannelProtocol.EVENT_TOKEN, "kEventToken", "eventToken")
        expectWire(ChannelProtocol.INVOCATION_ID, "kInvocationId", "invocationId")
        expectWire(ChannelProtocol.CLOSE_ID, "kCloseId", "closeId")
        expectWire(ChannelProtocol.HUB_URL, "kHubUrl", "hubUrl")
        expectWire(ChannelProtocol.DEVICE_ID, "kDeviceId", "deviceId")
        expectWire(ChannelProtocol.DEVICE_NAME, "kDeviceName", "deviceName")
        expectWire(ChannelProtocol.APP_ID, "kAppId", "appId")
        expectWire(ChannelProtocol.APP_NAME, "kAppName", "appName")
        expectWire(ChannelProtocol.REGISTRATION_COMMITTED, "kRegistrationCommitted", "committed")
        expectWire(ChannelProtocol.REGISTRATION_ABORTED, "kRegistrationAborted", "aborted")
        expectWire(ChannelProtocol.REGISTRATION_INDETERMINATE, "kRegistrationIndeterminate", "indeterminate")
        expectWire(ChannelProtocol.ERROR_REGISTRATION_LIMIT, "kErrorCodeRegistrationLimit", "registration_limit")
        expectWire(ChannelProtocol.ERROR_SCOPE_CLOSE_REENTRANT, "kErrorCodeScopeCloseReentrant", "scope_close_reentrant")
    }

    @Test
    fun `legacy auth policy aligned`() {
        expectWire(ChannelProtocol.AUTH_POLICY, "kAuthPolicyArgName", "authPolicy")
        expectWire(ChannelProtocol.AUTH_POLICY_DEFAULT, "kAuthPolicyDefault", "default")
        expectWire(ChannelProtocol.AUTH_POLICY_AUTO, "kAuthPolicyAuto", "auto")
        expectWire(ChannelProtocol.AUTH_POLICY_NONE, "kAuthPolicyNone", "none")
        expectWire(ChannelProtocol.ERROR_INVALID_ARGUMENTS, "kErrorCodeInvalidArguments", "invalid_arguments")
    }
}
