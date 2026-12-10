# flutter_debug_control_plane

Native Hub plugin for Flutter on Android, iOS, macOS and HarmonyOS.
Import `package:flutter_debug_control_plane/flutter_debug_control_plane.dart`
for both the bridge and the capability types. The plugin includes its Android
runtime and uses the platform plugin registry on each supported host.

See [the integration guide](GETTING_STARTED.md) for setup and lifecycle examples.

## Channel composition

| Channel | Name | Direction | Default |
|---|---|---|---|
| MethodChannel | `debug_control_plane/method` | bidirectional | on |
| EventChannel | `debug_control_plane/event` | native → Dart | **off** (YAGNI — Dart is an event producer, not consumer; contract reserved) |

## Legacy HTTP channel methods

| method | args | reply |
|---|---|---|
| `plane.start` | `{address, port, appMeta?}` (closed set — a non-null `authPolicy` is rejected with `unsupported_auth_policy`, see migration below) | `{uri: String?}` or PlatformException `bind_failed` (→ Dart `SocketException` errorCode=98, FF002-3) / `invalid_arguments` |
| `plane.stop` | `{}` | `null` |
| `capability.register` | `{capId, resources: [Decl], commands: [Decl]}` | `null`; duplicate id → error `duplicate` |
| `capability.unregister` | `{capId}` | `null` |
| `events.emit` | `{capId, event: {type, payload}}` | `null` (sequence assigned natively, §3.1) |
| `capability.state.update` | `{capId, state: Map}` | `null` (cache + push, §3.2.4 — no runBlocking) |
| `capability.invoke.result` | `{reqId, result \| error: {statusCode, code, message}}` | `null` |

## Lifecycle ownership

The Android carrier owns the native plane lifecycle. If a foreground Service
mounts the plane, that Service must call `plane.stop()` from its own destroy
path and then cancel the owning coroutine scope. A Dart `plane.stop` only stops
a fallback plane created by the plugin itself; it intentionally does not stop a
Service-mounted carrier plane.

Closing Flutter pages, detaching an engine, or swiping the app from recents does
not guarantee process death on Android. While the owner process or Service is
alive, the fixed discovery port `18080` remains bound. If another debug app then
starts on the same device, it will receive `bind_failed` / `EADDRINUSE` until
the original owner stops its plane or the apps use distinct ports.

## native → Dart (2 reverse invokes)

| method | args | Dart fills in via |
|---|---|---|
| `capability.invoke` | `{reqId, capId, routeKind: "resource"\|"command", routeIndex, pathParams, body}` | `capability.invoke.result` |
| `capability.state.pull` | `{reqId, capId}` (rare — Dart pushes eagerly) | `capability.state.result` |

## Decl schema

```jsonc
{ "method": "GET", "path": ["profiles", "{id}"], "description": "..." }
```

⚠️ **`path` is a JSON array** (PROTOCOL.md §2.3 cross-language pitfall) —
never a `/`-joined string. `routeIndex` locates the handler by
registration-list index (no second path-string match). Reverse-invoke
timeout: 30s → 500 `internal_error` (decision B4).

## Migration: authorization removed (R008)

The authorization surface is deleted — the plugin mounts a plain,
unauthenticated plane. Old API → new reality:

| Removed (0.2.x–0.5.x) | Replacement |
|---|---|
| `AuthPolicy` enum (`defaultPolicy`/`auto`/`none`) | nothing — delete the import and usage |
| `start(authPolicy: …)` | `start(address:, port:)` (channel args are the closed set `{address, port, appMeta}`) |
| `auth.approve` / `auth.deny` / `auth.revoke` / `auth.status` methods | gone — old Dart code gets notImplemented / `MissingPluginException` |
| `DebugAuthStore` injection, `auth.request` host callback | gone — no approval flow exists |

- Hosts that still send a **non-null** `authPolicy` in `plane.start`
  (`"default"`, `"auto"`, `"none"`, or any unknown string) fail fast with
  `PlatformException(unsupported_auth_policy)` and the plane never mounts —
  an explicit failure, not a silent downgrade. An explicit `null` value
  behaves as the default and mounts normally.
- The legacy HTTP plane needs no token: `/hello` is always full (no
  `authRequired`/`authStatus`/`authEndpoints`), `POST /auth/*` returns
  `404 not_found`, `Authorization` headers are ignored, and `/events`
  connects directly (first frame `: connected`). Existing Python clients
  connect with zero changes after dropping their claim/token code.
- Historical token files (`debug_auth_tokens.json`) are neither read nor
  deleted.
- Wire compatibility matrix: [../PROTOCOL.md](../PROTOCOL.md) §2; release
  mapping: [../CHANGELOG.md](../CHANGELOG.md) (Unreleased).

## Constants

Dart `lib/src/channel_protocol.dart` and Kotlin
`android/.../ChannelProtocol.kt` must stay **string-identical** — guarded by
`test/channel_protocol_alignment_test.dart` (Dart side) which reads the
Kotlin file and asserts every literal.

## Standalone verification build (no Flutter host app)

```bash
../flutter_debug_control_plane/tool/fetch_flutter_artifacts.sh   # embedding jars into android/libs/
cd android && /path/to/kotlin/gradlew -p . testDebugUnitTest assembleDebug
```
