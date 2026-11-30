import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import '../lib/src/channel_protocol.dart';

void main() {
  test('hub wire constants match Kotlin and retain legacy auth', () {
    final source = File('android/src/main/kotlin/com/pantas/debug/controlplane/flutter/ChannelProtocol.kt').readAsStringSync();
    final values = <String, String>{
      'PLANE_START_HUB': kMethodPlaneStartHub,
      'CAPABILITY_RESOLVE_OR_ABORT': kMethodCapabilityResolveOrAbort,
      'CAPABILITY_CLOSE_BEGIN': kMethodCapabilityCloseBegin,
      'CAPABILITY_CLOSE_AWAIT': kMethodCapabilityCloseAwait,
      'REGISTRATION_ID': kRegistrationId,
      'ENGINE_EPOCH': kEngineEpoch,
      'INVOCATION_ID': kInvocationId,
      'CLOSE_ID': kCloseId,
      'HUB_URL': kHubUrl,
      'DEVICE_ID': kDeviceId,
      'DEVICE_NAME': kDeviceName,
      'APP_ID': kAppId,
      'APP_NAME': kAppName,
      'REGISTRATION_COMMITTED': kRegistrationCommitted,
      'REGISTRATION_ABORTED': kRegistrationAborted,
      'REGISTRATION_INDETERMINATE': kRegistrationIndeterminate,
      'ERROR_REGISTRATION_LIMIT': kErrorCodeRegistrationLimit,
      'ERROR_SCOPE_CLOSE_REENTRANT': kErrorCodeScopeCloseReentrant,
      'AUTH_POLICY': kAuthPolicyArgName,
      'AUTH_REQUEST': kMethodAuthRequest,
    };
    for (final item in values.entries) {
      expect(source, contains('const val ${item.key} = "${item.value}"'), reason: item.key);
    }
  });
}
