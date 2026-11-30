package com.pantas.debug.controlplane.flutter

import java.io.File
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * FF001-1 mirror guard (Kotlin side): every Kotlin constant literal must be
 * present in the Dart side `lib/src/channel_protocol.dart` — the Dart side
 * runs the reciprocal test (`test/channel_protocol_alignment_test.dart`),
 * so drift in either direction fails CI.
 */
class ChannelProtocolAlignmentTest {

    private val dartFile: File = File(
        "src/../../lib/src/channel_protocol.dart",
    )

    private fun expectDartContains(dartLiteral: String, ktName: String) {
        val source = dartFile.readText()
        assertTrue(
            "Dart channel_protocol.dart drifted: literal '$dartLiteral' (Kotlin $ktName) missing",
            source.contains("const String ${toDartConstName(ktName)} = '$dartLiteral';"),
        )
    }

    /**
     * METHOD_CHANNEL -> kMethodChannel, PLANE_START -> kMethodPlaneStart,
     * ERROR_DUPLICATE -> kErrorCodeDuplicate (prefix-aware conversion —
     * mirrors the Dart naming scheme in channel_protocol.dart).
     */
    private fun toDartConstName(ktName: String): String = when (ktName) {
        "METHOD_CHANNEL" -> "kMethodChannel"
        "EVENT_CHANNEL" -> "kEventChannel"
        "PLANE_START" -> "kMethodPlaneStart"
        "PLANE_STOP" -> "kMethodPlaneStop"
        "CAPABILITY_REGISTER" -> "kMethodCapabilityRegister"
        "CAPABILITY_UNREGISTER" -> "kMethodCapabilityUnregister"
        "EVENTS_EMIT" -> "kMethodEventsEmit"
        "CAPABILITY_STATE_UPDATE" -> "kMethodCapabilityStateUpdate"
        "CAPABILITY_INVOKE_RESULT" -> "kMethodCapabilityInvokeResult"
        "AUTH_REQUEST" -> "kMethodAuthRequest"
        "AUTH_APPROVE" -> "kMethodAuthApprove"
        "AUTH_DENY" -> "kMethodAuthDeny"
        "AUTH_REVOKE" -> "kMethodAuthRevoke"
        "AUTH_STATUS" -> "kMethodAuthStatus"
        "CAPABILITY_INVOKE" -> "kMethodCapabilityInvoke"
        "CAPABILITY_STATE_PULL" -> "kMethodCapabilityStatePull"
        "CAPABILITY_STATE_RESULT" -> "kMethodCapabilityStateResult"
        "ROUTE_KIND_RESOURCE" -> "kRouteKindResource"
        "ROUTE_KIND_COMMAND" -> "kRouteKindCommand"
        "ERROR_DUPLICATE" -> "kErrorCodeDuplicate"
        "ERROR_NOT_REGISTERED" -> "kErrorCodeNotRegistered"
        "ERROR_BIND_FAILED" -> "kErrorCodeBindFailed"
        "PLANE_START_HUB" -> "kMethodPlaneStartHub"
        "CAPABILITY_RESOLVE_OR_ABORT" -> "kMethodCapabilityResolveOrAbort"
        "CAPABILITY_CLOSE_BEGIN" -> "kMethodCapabilityCloseBegin"
        "CAPABILITY_CLOSE_AWAIT" -> "kMethodCapabilityCloseAwait"
        "REGISTRATION_ID" -> "kRegistrationId"
        "ENGINE_EPOCH" -> "kEngineEpoch"
        "INVOCATION_ID" -> "kInvocationId"
        "CLOSE_ID" -> "kCloseId"
        "HUB_URL" -> "kHubUrl"
        "DEVICE_ID" -> "kDeviceId"
        "DEVICE_NAME" -> "kDeviceName"
        "APP_ID" -> "kAppId"
        "APP_NAME" -> "kAppName"
        "REGISTRATION_COMMITTED" -> "kRegistrationCommitted"
        "REGISTRATION_ABORTED" -> "kRegistrationAborted"
        "REGISTRATION_INDETERMINATE" -> "kRegistrationIndeterminate"
        "ERROR_REGISTRATION_LIMIT" -> "kErrorCodeRegistrationLimit"
        "ERROR_SCOPE_CLOSE_REENTRANT" -> "kErrorCodeScopeCloseReentrant"
        else -> throw IllegalArgumentException("unmapped constant $ktName")
    }


    @Test
    fun `channel names aligned`() {
        expectDartContains(ChannelProtocol.METHOD_CHANNEL, "METHOD_CHANNEL")
        expectDartContains(ChannelProtocol.EVENT_CHANNEL, "EVENT_CHANNEL")
    }

    @Test
    fun `forward methods aligned`() {
        expectDartContains(ChannelProtocol.PLANE_START, "PLANE_START")
        expectDartContains(ChannelProtocol.PLANE_STOP, "PLANE_STOP")
        expectDartContains(ChannelProtocol.CAPABILITY_REGISTER, "CAPABILITY_REGISTER")
        expectDartContains(ChannelProtocol.CAPABILITY_UNREGISTER, "CAPABILITY_UNREGISTER")
        expectDartContains(ChannelProtocol.EVENTS_EMIT, "EVENTS_EMIT")
        expectDartContains(ChannelProtocol.CAPABILITY_STATE_UPDATE, "CAPABILITY_STATE_UPDATE")
        expectDartContains(ChannelProtocol.CAPABILITY_INVOKE_RESULT, "CAPABILITY_INVOKE_RESULT")
        expectDartContains(ChannelProtocol.AUTH_APPROVE, "AUTH_APPROVE")
        expectDartContains(ChannelProtocol.AUTH_DENY, "AUTH_DENY")
        expectDartContains(ChannelProtocol.AUTH_REVOKE, "AUTH_REVOKE")
        expectDartContains(ChannelProtocol.AUTH_STATUS, "AUTH_STATUS")
    }

    @Test
    fun `reverse invokes aligned`() {
        expectDartContains(ChannelProtocol.CAPABILITY_INVOKE, "CAPABILITY_INVOKE")
        expectDartContains(ChannelProtocol.AUTH_REQUEST, "AUTH_REQUEST")
        expectDartContains(ChannelProtocol.CAPABILITY_STATE_PULL, "CAPABILITY_STATE_PULL")
        expectDartContains(ChannelProtocol.CAPABILITY_STATE_RESULT, "CAPABILITY_STATE_RESULT")
    }

    @Test
    fun `routeKind literals aligned`() {
        expectDartContains(ChannelProtocol.ROUTE_KIND_RESOURCE, "ROUTE_KIND_RESOURCE")
        expectDartContains(ChannelProtocol.ROUTE_KIND_COMMAND, "ROUTE_KIND_COMMAND")
    }

    @Test
    fun `error codes aligned`() {
        expectDartContains(ChannelProtocol.ERROR_DUPLICATE, "ERROR_DUPLICATE")
        expectDartContains(ChannelProtocol.ERROR_NOT_REGISTERED, "ERROR_NOT_REGISTERED")
        expectDartContains(ChannelProtocol.ERROR_BIND_FAILED, "ERROR_BIND_FAILED")
    }
    @Test
    fun `hub lifecycle constants aligned`() {
        expectDartContains(ChannelProtocol.PLANE_START_HUB, "PLANE_START_HUB")
        expectDartContains(ChannelProtocol.CAPABILITY_RESOLVE_OR_ABORT, "CAPABILITY_RESOLVE_OR_ABORT")
        expectDartContains(ChannelProtocol.CAPABILITY_CLOSE_BEGIN, "CAPABILITY_CLOSE_BEGIN")
        expectDartContains(ChannelProtocol.CAPABILITY_CLOSE_AWAIT, "CAPABILITY_CLOSE_AWAIT")
        expectDartContains(ChannelProtocol.REGISTRATION_ID, "REGISTRATION_ID")
        expectDartContains(ChannelProtocol.ENGINE_EPOCH, "ENGINE_EPOCH")
        expectDartContains(ChannelProtocol.INVOCATION_ID, "INVOCATION_ID")
        expectDartContains(ChannelProtocol.CLOSE_ID, "CLOSE_ID")
        expectDartContains(ChannelProtocol.HUB_URL, "HUB_URL")
        expectDartContains(ChannelProtocol.DEVICE_ID, "DEVICE_ID")
        expectDartContains(ChannelProtocol.DEVICE_NAME, "DEVICE_NAME")
        expectDartContains(ChannelProtocol.APP_ID, "APP_ID")
        expectDartContains(ChannelProtocol.APP_NAME, "APP_NAME")
        expectDartContains(ChannelProtocol.REGISTRATION_COMMITTED, "REGISTRATION_COMMITTED")
        expectDartContains(ChannelProtocol.REGISTRATION_ABORTED, "REGISTRATION_ABORTED")
        expectDartContains(ChannelProtocol.REGISTRATION_INDETERMINATE, "REGISTRATION_INDETERMINATE")
        expectDartContains(ChannelProtocol.ERROR_REGISTRATION_LIMIT, "ERROR_REGISTRATION_LIMIT")
        expectDartContains(ChannelProtocol.ERROR_SCOPE_CLOSE_REENTRANT, "ERROR_SCOPE_CLOSE_REENTRANT")
    }

}
