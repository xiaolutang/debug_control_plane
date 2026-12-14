# 架构宪法

## 项目定位

`debug_control_plane` 是多产品复用的调试控制平面基础设施，由 Flutter 插件与 Python Hub/MCP 工具组成。

## 硬约束

- 零业务依赖：control plane 不得 import 业务包；业务应用只能向下依赖 control plane。
- 协议真相源：HTTP/SSE 与中心 hub WebSocket 的协议以 `PROTOCOL.md` 和跨语言 `fixtures/` 为准，两条通道的契约和迁移关系须同步维护。
- 跨语言一致：Kotlin、Dart、Flutter plugin、Python 的字段、错误码、协议版本必须同步演进。
- 根 Gradle 直接编译插件内的 Android 核心源码，运行 JVM 与跨语言验证。平台插件由 Flutter 工具链构建。
- 生命周期归宿主：debug plane 不自动启动；宿主显式选择并管理 HTTP 或中心接入的 start/stop、scope 与端口或连接生命周期，两种模式不互相隐式启动。
- Flutter 中心连接归属原生平台：使用中心模式时，由对应宿主平台的原生实现主动建立和维护中心连接；Dart 只经平台通道提供配置及页面能力，不建立中心连接。
- 共享控制面生命周期：同进程共享的原生控制面与连接由独立于单个 Flutter engine 的 owner 管理；单个 engine 退出不得关闭仍被其他使用者持有的控制面或连接，service 持有的控制面与连接由 service 管理。

## 模块边界

- `flutter_debug_control_plane/`：Flutter 应用只依赖这个插件包。它导出 Dart 能力类型，首次启动或登记时绑定当前引擎的 MethodChannel；Android 的 Kotlin 源码、iOS/macOS 共用的 Swift 源码和鸿蒙的 ArkTS 源码随包交付。各平台原生层负责中心连接、登记和分发。
- `python/`：常驻 Hub 管理 App 连接、实例与会话路由。MCP stdio 入口默认连接或启动共享本机 Hub。并发启动由目标监听套接字仲裁，获得监听权的入口将套接字传给独立 Hub 进程。关闭 MCP 会话只释放该会话。迁移期仍有设备发现、设备池及 HTTP adapter。
- `ci/`：跨语言全量守卫、零业务依赖、协议版本和发布前置检查。

## 中心接入与迁移约束

- 按 DEC-R008-01/02，目标中心接入和调试操作不提供鉴权或授权流程；显式保留的 legacy HTTP 模式在新版本也无鉴权。历史最终授权、强制授权门、bootstrap 与 Bearer 规定不再是架构不变量。
- R008 迁移期间，旧授权代码和公开接口可以暂存，直到相关实现及调用方能够原子删除；暂存只描述当前实现，不赋予新 hub 鉴权要求，也不代表迁移已完成。最终移除授权逻辑和公开 API，新路径不读取或传送旧凭证，历史 token 文件不自动删除。
- MCP adapter 架构保留为中心的会话入口，不把 App 改成完整 MCP server；新旧版本的兼容边界及破坏性迁移以 `PROTOCOL.md` 和迁移文档为准。

## 验证入口

- 全量：`bash ci/ci-check-all.sh`
- Kotlin：`./gradlew build`
- Dart：`bash ci/r008-local-flutter-test.sh example`
- Flutter plugin：`cd flutter_debug_control_plane && fvm flutter test`
- Python：`cd python && ${PYTHON_BIN:-python3} -m pytest tests -q --no-header`
- 鸿蒙 Flutter 原生中心、页面双会话和双引擎：`bash .dev-flow/R011/test-overrides/R011-BF003/integration-backend.sh`。需要 OHOS Flutter FVM 版本和在线 HDC 开发目标，环境配置见 [接入指南](../flutter_debug_control_plane/GETTING_STARTED.md)。
