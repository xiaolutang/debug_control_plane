# debug_control_plane

Multi-product reusable **debug control plane** infrastructure (Dart + Python monorepo).
多产品复用的 **调试控制平面** 基础设施（Dart + Python 单体仓库）。

Split out from an internal Flutter app's debug control plane into a standalone repo for horizontal reuse across products.
从一个内部 Flutter 应用的调试控制平面抽离为独立仓库，供多产品横向复用。

## Structure / 结构

- `dart/` — Dart package `debug_control_plane` (Transport / ControlPlane / Capability)
- `kotlin/` — Kotlin core `com.github.xiaolutang:debug_control_plane` (JVM pure library; Android native hosts)
- `flutter_debug_control_plane/` — Flutter plugin bridging Dart capabilities to the Kotlin core (Android)
- `python/` — Python package `debug-control-plane` (`device_discovery` + `mcp_plane`)
- `ci/` — Repo-level checks (dependency direction guards, etc.) / repo 级检查（依赖方向守护等）

## Dependency invariant (hard) / 依赖不变量（硬约束）

Business apps → plane (`debug_control_plane`).
业务应用 → 平面（`debug_control_plane`）。

`debug_control_plane` **NEVER** imports business code. This is enforced by `ci/zero-business-dep-check.sh`.
`debug_control_plane` **绝不** import 业务代码。由 `ci/zero-business-dep-check.sh` 强制执行。

## Distribution / 分发

- Dart: [`pub.dev`](https://pub.dev/packages/debug_control_plane) (`debug_control_plane`)
- Kotlin core: [`JitPack`](https://jitpack.io/#xiaolutang/debug_control_plane) — `com.github.xiaolutang:debug_control_plane`
- Flutter plugin: [`pub.dev`](https://pub.dev/packages/flutter_debug_control_plane) (`flutter_debug_control_plane`)
- Python: [`PyPI`](https://pypi.org/project/debug-control-plane/) (`debug-control-plane`) + git tag; dev mode uses `pip install -e .`
- Python：[`PyPI`](https://pypi.org/project/debug-control-plane/)（`debug-control-plane`）+ git tag；开发模式用 `pip install -e .`

**Version alignment / 版本对齐**: `0.5.3` is the latest fully aligned set
for kotlin (JitPack) / dart (pub.dev) / flutter plugin (pub.dev) / Python
(PyPI). Use the same version across packages for a verified-compatible
combination.
**版本对齐**：`0.5.3` 是 kotlin（JitPack）/ dart（pub.dev）/ flutter 插件
（pub.dev）/ Python（PyPI）最新完整对齐组合。消费端请使用同一版本号，即
已验证兼容组合。

Licensed under the MIT License — see [LICENSE](LICENSE).
采用 MIT 许可证授权——见 [LICENSE](LICENSE)。

## Integration guide / 接入指南

- New Flutter project? See [`dart/GETTING_STARTED.md`](dart/GETTING_STARTED.md) — 5-step integration (dependency → import → capability → assemble → verify), capability authoring, platform support matrix, and common pitfalls.
  新 Flutter 项目接入？见 [`dart/GETTING_STARTED.md`](dart/GETTING_STARTED.md) —— 5 步接入（依赖 → import → 实现 capability → 装配启动 → 验证）+ capability 编写规范 + 平台支持矩阵 + 常见坑。
- Android native (or any JVM) project? See [`kotlin/README.md`](kotlin/README.md) — JitPack dependency, `Application` wiring, start-once semantics, capability authoring.
  Android 原生（或任意 JVM）项目接入？见 [`kotlin/README.md`](kotlin/README.md) —— JitPack 依赖、`Application` 装配、start-once 启动语义、capability 编写。

## Version / 版本

Current aligned release: `0.5.3`. API unstable (expect breaking changes without
a major bump until the first stable release).
当前对齐版本：`0.5.3`。API 不稳定（在首个稳定版之前，次版本号变更也可能含破坏性改动）。

## Breaking migration (unreleased) / 破坏性迁移（未发布）

The R008 development line removes the debug-plane authorization surface on
every stack: `/auth/*` routes are gone (`404 not_found`), the `Authorization`
header is ignored, and the legacy HTTP plane is usable without any token.
Dart/Kotlin auth APIs (`DebugAuth*`, `AuthPolicy`, `start(authPolicy:)`) are
deleted — hosts that still pass a non-null `authPolicy` fail fast with
`unsupported_auth_policy` (the plane never mounts). Python MCP entry points
move to the central hub assembly (`create_hub(...)`, console script
`debug-control-plane-hub`); the legacy direct-HTTP adapter raises an explicit
incompatibility error. Historical token files are neither read nor deleted.
R008 开发线在所有技术栈移除调试面授权：`/auth/*` 路由已删除（`404 not_found`）、
`Authorization` 头被忽略、legacy HTTP 无需任何 token 即可用。Dart/Kotlin 授权 API
（`DebugAuth*`、`AuthPolicy`、`start(authPolicy:)`）已删除——仍传非空 `authPolicy`
的宿主会以 `unsupported_auth_policy` 明确失败（plane 不挂载）。Python MCP 入口迁移
到中心 hub 装配（`create_hub(...)`、控制台脚本 `debug-control-plane-hub`）；旧直连
HTTP adapter 明确报不兼容。历史 token 文件不读取、不自动删除。

Compatibility matrix and migration steps: [PROTOCOL.md](PROTOCOL.md) §2 and
[CHANGELOG.md](CHANGELOG.md) (Unreleased).
兼容矩阵与迁移步骤见 [PROTOCOL.md](PROTOCOL.md) §2 与 [CHANGELOG.md](CHANGELOG.md)
（Unreleased）。

## Origin / 来源

Extracted from an internal app's debug control plane into this standalone repo. See [CHANGELOG.md](CHANGELOG.md) for the release history.
抽自一个内部应用的调试控制平面，抽离为本独立仓库。发布历史见 [CHANGELOG.md](CHANGELOG.md)。
