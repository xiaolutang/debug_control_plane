/// Flutter API for registering Dart capabilities with the native control plane.
/// Use [NativeControlPlaneBridge] for engine operations and [PageCapabilityScope]
/// to register and release the capabilities of a page.
library flutter_debug_control_plane;

export 'src/bridge_capability.dart';
export 'src/channel_protocol.dart';
export 'src/page_capability_scope.dart';
export 'src/native_control_plane_bridge.dart';
export 'src/capability.dart';
export 'src/debug_event.dart';
export 'src/route_failure.dart';
