# debug_control_plane

Multi-product reusable **debug control plane** infrastructure (Dart + Python monorepo).
多产品复用的 **调试控制平面** 基础设施（Dart + Python 单体仓库）。

Split out from an internal Flutter app's debug control plane into a standalone repo for horizontal reuse across products.
从一个内部 Flutter 应用的调试控制平面抽离为独立仓库，供多产品横向复用。

## Structure / 结构

- `flutter_debug_control_plane/` — Self-contained Flutter plugin with native Hub connections on Android, iOS, macOS and HarmonyOS
- `python/` — Python package `debug-control-plane` (`device_discovery` + `mcp_plane`)
- `ci/` — Repo-level checks (dependency direction guards, etc.) / repo 级检查（依赖方向守护等）

## Dependency invariant (hard) / 依赖不变量（硬约束）

Business apps → plane (`debug_control_plane`).
业务应用 → 平面（`debug_control_plane`）。

`debug_control_plane` **NEVER** imports business code. This is enforced by `ci/zero-business-dep-check.sh`.
`debug_control_plane` **绝不** import 业务代码。由 `ci/zero-business-dep-check.sh` 强制执行。

## Distribution / 分发

- Flutter plugin: [`pub.dev`](https://pub.dev/packages/flutter_debug_control_plane) (`flutter_debug_control_plane`)
- Python: [`PyPI`](https://pypi.org/project/debug-control-plane/) (`debug-control-plane`) + git tag; dev mode uses `pip install -e .`
- Python：[`PyPI`](https://pypi.org/project/debug-control-plane/)（`debug-control-plane`）+ git tag；开发模式用 `pip install -e .`

Licensed under the MIT License — see [LICENSE](LICENSE).
采用 MIT 许可证授权——见 [LICENSE](LICENSE)。

## Integration guide / 接入指南

- Flutter apps: see the [standalone plugin integration guide](flutter_debug_control_plane/GETTING_STARTED.md).
  Flutter 宿主只添加一个插件依赖，接入步骤见[插件接入指南](flutter_debug_control_plane/GETTING_STARTED.md)。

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

业务项目的 MCP 配置、共享 Hub 自动启动和手机连接方式见 [Python 接入说明](python/README.md#多项目共享本机-hubmacos)。
