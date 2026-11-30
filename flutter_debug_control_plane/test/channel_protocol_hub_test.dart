import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('hub method and field literals match the wire contract', () {
    expect(kMethodPlaneStartHub, 'plane.startHub');
    expect(kMethodPlaneStopHub, 'plane.stopHub');
    expect(kMethodEngineDescribe, 'engine.describe');
    expect(kMethodPlaneHubState, 'plane.hubState');
    expect(kMethodPlaneHubStateChanged, 'plane.hubStateChanged');
    expect(kMethodCapabilityResolveOrAbort, 'capability.resolveOrAbort');
    expect(kMethodCapabilityCloseBegin, 'capability.closeBegin');
    expect(kMethodCapabilityCloseAwait, 'capability.closeAwait');
    expect(kRegistrationId, 'registrationId');
    expect(kEngineEpoch, 'engineEpoch');
    expect(kOperationId, 'operationId');
    expect(kGeneration, 'generation');
    expect(kEventToken, 'eventToken');
    expect(kInvocationId, 'invocationId');
    expect(kCloseId, 'closeId');
    expect(kHubUrl, 'hubUrl');
    expect(kDeviceId, 'deviceId');
    expect(kDeviceName, 'deviceName');
    expect(kAppId, 'appId');
    expect(kAppName, 'appName');
    expect(kRegistrationCommitted, 'committed');
    expect(kRegistrationAborted, 'aborted');
    expect(kRegistrationIndeterminate, 'indeterminate');
    expect(kErrorCodeRegistrationLimit, 'registration_limit');
    expect(kErrorCodeScopeCloseReentrant, 'scope_close_reentrant');
  });

  test('legacy auth method and policy literals remain compatible', () {
    expect(kMethodAuthApprove, 'auth.approve');
    expect(kMethodAuthDeny, 'auth.deny');
    expect(kMethodAuthRevoke, 'auth.revoke');
    expect(kMethodAuthStatus, 'auth.status');
    expect(kMethodAuthRequest, 'auth.request');
    expect(kAuthPolicyArgName, 'authPolicy');
    expect(kAuthPolicyDefault, 'default');
    expect(kAuthPolicyAuto, 'auto');
    expect(kAuthPolicyNone, 'none');
    expect(kErrorCodeInvalidArguments, 'invalid_arguments');
  });
}
