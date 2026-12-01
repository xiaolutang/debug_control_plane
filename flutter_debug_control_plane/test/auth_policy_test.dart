import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

/// R008-BF015 transitional semantics (Dart side wire mirror — the real
/// native rejection is asserted by the rewritten PluginAuthPolicyTest on
/// the Android JVM; the public Dart API removal lands in BF021).
///
/// - Omitted authPolicy: the channel args carry NO authPolicy key and
///   start() succeeds (kept from R006 T2, byte-compatible with 0.5.1).
/// - Explicit authPolicy: the native side (mock mirrors the new wire
///   contract) rejects with PlatformException code
///   `unsupported_auth_policy` and start() rethrows it verbatim.
/// - AuthPolicy wireName/fromWire mapping assertions stay — the Dart enum
///   lives until BF021.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  /// Route outgoing platform messages into [sent]; reply to plane.start with
  /// a minimal uri map (absent authPolicy) or the transitional rejection
  /// (any explicit authPolicy).
  void capture(List<MethodCall> sent) {
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(
      const MethodChannel(kMethodChannel),
      (call) async {
        sent.add(call);
        if (call.method == kMethodPlaneStart) {
          final args = (call.arguments as Map).cast<String, Object?>();
          if (args.containsKey('authPolicy')) {
            throw PlatformException(
              code: 'unsupported_auth_policy',
              message:
                  'authPolicy is no longer supported: ${args['authPolicy']}',
            );
          }
          return <String, Object?>{'uri': 'http://127.0.0.1:1'};
        }
        return null;
      },
    );
  }

  group('T1: wireName mapping', () {
    test('three values map to lowercase wire literals', () {
      expect(AuthPolicy.defaultPolicy.wireName, 'default');
      expect(AuthPolicy.auto.wireName, 'auto');
      expect(AuthPolicy.none.wireName, 'none');
    });
  });

  group('T2: start() without authPolicy stays byte-compatible', () {
    test('channel args contain NO authPolicy key when omitted', () async {
      final sent = <MethodCall>[];
      capture(sent);

      final bridge = NativeControlPlaneBridge();
      final uri = await bridge.start(address: '127.0.0.1', port: 18080);

      final call = sent.firstWhere((c) => c.method == kMethodPlaneStart);
      final args = (call.arguments as Map).cast<String, Object?>();
      expect(args.containsKey('authPolicy'), isFalse,
          reason: '0.5.1 byte compatibility: absent param must stay absent');
      expect(uri, Uri.parse('http://127.0.0.1:1'));
      await bridge.dispose();
    });
  });

  group('T3: start() with an explicit authPolicy is rejected', () {
    test('every policy value rethrows unsupported_auth_policy verbatim',
        () async {
      for (final policy in AuthPolicy.values) {
        final sent = <MethodCall>[];
        capture(sent);

        final bridge = NativeControlPlaneBridge();
        await expectLater(
          bridge.start(
            address: '127.0.0.1',
            port: 18080,
            authPolicy: policy,
          ),
          throwsA(
            isA<PlatformException>()
                .having((e) => e.code, 'code', 'unsupported_auth_policy'),
          ),
        );
        final call = sent.firstWhere((c) => c.method == kMethodPlaneStart);
        expect((call.arguments as Map)['authPolicy'], policy.wireName);
        await bridge.dispose();
      }
    });
  });

  group('T4: fromWire', () {
    test('null -> defaultPolicy (0.5.1 absent-param semantics)', () {
      expect(AuthPolicy.fromWire(null), AuthPolicy.defaultPolicy);
    });

    test('unknown wire value throws ArgumentError', () {
      expect(() => AuthPolicy.fromWire('bogus'), throwsArgumentError);
    });

    test('legal wire values roundtrip', () {
      for (final policy in AuthPolicy.values) {
        expect(AuthPolicy.fromWire(policy.wireName), policy);
      }
    });
  });
}
