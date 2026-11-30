# Flutter Android 共享 plane 生命周期风险

状态：开放；本说明为独立补充证据，不修改已冻结的 analysis manifest 或其引用文件。

## 可触发条件与影响

同一进程中，engine A 的 Flutter plugin 首先创建 fallback `ControlPlane` 并将其挂到 `PlaneCarrier`；engine B 随后通过 `ensurePlane` 复用该 plane。若 A 先 detach，当前 `onDetachedFromEngine` 只检查 carrier 是否仍指向该 plane，就可能停止并卸载它，即使 B 仍在使用。A 创建 plane 时还把自己的 coroutine scope 传入 plane，简单跳过 stop 但仍取消该 scope 也不足以维持 B 的能力收集与生命周期。若使用依赖 A 的 MethodChannel 的 auth manager，A detach 后鉴权回调也无法认为仍可用。

以上结论来自当前源码路径的静态检查，并非已完成的双 Flutter engine 真机复现；尚无覆盖该生命周期的双 engine 自动测试，不能将该风险视作已修复。相关代码为 `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt` 的 `onDetachedFromEngine`、`ensurePlane`，以及 `NativeControlPlaneBridge.kt` 的 `PlaneCarrier`。

## 已有验证及边界

2026-11-27 在隔离复制的 Android 插件和 Kotlin core 上新增 JVM 回归用例 `SharedPlaneRegressionTest.kt`：owner A 的 fallback plane 已挂载，peer B 通过 `plane.start` 加入并经插件通道成功注册能力，然后分别调用 A 的 detach 和 `plane.stop`；期望 B 的 plane 仍在，两种路径实际均失败：`expected same: ControlPlane ... was not: null`。运行 `./gradlew -p /private/tmp/r008-lifecycle/flutter_debug_control_plane/android testDebugUnitTest --offline -PflutterDebugJar=/opt/homebrew/share/flutter/bin/cache/artifacts/engine/android-arm/flutter.jar --tests '*SharedPlaneRegressionTest'`，2 tests、2 failed；源码及 XML 保存在本目录。该测试通过反射布置 plugin 状态并使用 fake channel，不等同于两个真实 Flutter engine 或真机；确认现有生命周期代码存在可复现缺陷，尚未修复。测试没有连接 Android 设备。

随后增加同配置双 engine 的 hub 启动检查并重跑：3 tests、3 failed。两个插件都接受启动，但各自持有不同 `HubClient` 对象；该早期测试连接指向不可达本地地址，只证明重复创建并启动客户端，不证明两个真实连接已建立。完整修复需同时处理 owner 引用计数、共享连接、不同配置冲突、最后释放和回调屏障。

2026-11-28 经独立复核后，第三项不再依赖客户端对象身份，改由真实本地 Python hub 观察连接代次：同配置的两个模拟 plugin 启动后，约 2.6 秒内同一实例的 generation 从 2 增至 4，表明连接发生替换；首次尝试等待两个客户端同时在线超时，其中一端重试，符合相互抢占现象。退出测试改为等待 owner scope 结束，测试主体增加 finally 清理。最新运行 3 项、3 项按预期失败；当前 XML 和测试源码对应本次重跑。运行命令须设置 `DCP_HUB_ROOT` 和 `HUB_TEST_PYTHON`，并使用本节 Gradle 命令。两个 plugin 仍是 JVM 模拟而非真实 Flutter engine，不能作为设备验收或修复通过证据。

2026-11-27 在当前工作区运行 `./gradlew -p flutter_debug_control_plane/android testDebugUnitTest --offline -PflutterDebugJar=/opt/homebrew/share/flutter/bin/cache/artifacts/engine/android-arm/flutter.jar`，构建和测试通过。这些 JVM 测试没有证明两个真实 Flutter engine 共享 plane 时的 detach 安全。

另已确认 legacy 事件仅携 scoped key 时无法区分同键重注册前后的迟到事件。Android 侧新增可选 `eventToken` 匹配及重注册测试；只有 Dart 注册和事件泵都为每次注册发送独立 token 时才有该保护。旧二进制不发送 token 时继续保留 legacy 兼容行为，不能声称具备迟到事件隔离；双端接线与真实 Flutter engine 测试仍需核验。

## 后续实现与验收建议

为 fallback plane 建立独立于任何 engine 的生命周期所有者，并以原子 acquire/release 记录每个 engine 的加入及退出；最后一个引用释放后，按可等待顺序关闭 hub、注册和 plane，禁止 owner 先退出时停止仍被使用的 plane。区分 service 自有 plane，避免 plugin 接管服务生命周期。明确旧 engine detach 后 auth channel 如何转移或安全失效；不要假定保留原 auth manager 即可继续服务。对并发首次创建、join 与 detach、最终释放、重建及失败回滚建立锁定与测试。

验收应使用两个独立 Flutter engine 和真实 native plane：A 创建、B 加入，A detach 后 B 的请求/事件/关闭仍可用；B 最后退出后资源最终释放；覆盖两 engine 并发 start/detach、service-owned plane、auth 配置及旧 channel 不可用。事件侧还需用真实通道覆盖同键重注册后旧事件被拒、旧 in-flight 调用不误投，以及新旧 SDK 兼容限制。
