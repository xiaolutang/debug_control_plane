# 项目变更摘要

## 2026-12-07

- 归档 R011 `ohos-native-hub`，三项任务通过独立验收。鸿蒙 Flutter 插件通过 ArkTS 管理原生 WebSocket 连接、引擎引用和 v2 页面能力注册。最后一个引擎释放时断开中心。
- 在 Mac 使用 FVM `ohos/3.41.10-ohos-1.0.1` 构建临时 HAP，在 arm64 鸿蒙模拟器上两次安装并运行。两个 MCP 会话分别观察到页面工具出现和撤回。页面关闭后的旧请求返回 410，处理计数保持不变。同进程引擎 A 释放后 B 继续响应，最后释放 B 后中心观察到断开。测试包和两条回程均回收。[验收记录](R011/evidence/R011-BF003.md)
- 三项任务的 domain 均为 integration。页面生命周期由运行中的 Flutter 宿主验证，visual-verify 不适用。

## 2026-12-04

- 归档 R009 `dynamic-page-capabilities`：动态页面能力协议 v2 链全量落地——页面级动态 capability（进入注册/离开释放/变更合并窗口/epoch 切换防串扰/静默丢失主动查询恢复）+ 中心 hub 动态工具视图实时刷新 + 三端 SDK 对齐 + 真实跨语言互通 e2e + 跨语言新增代码覆盖率检具 + 全量 CI 接入。
- 14 项任务全 verified commit：BF001-BF003 协议 v2 与跨语言 fixtures 真相源 → BF004-BF006 中心注册/会话/通知动态化 → BF007-BF009 Kotlin/Dart/Flutter 三端 SDK → BF013 回归与收敛 → BF014 四端行覆盖率检具（ci/r009-coverage.sh，0.80 门槛，python 0.95/kotlin 0.98/dart+flutter EMPTY 声明）→ BF010 真实跨语言中心多 MCP 会话故障注入 e2e（ci/r009-dynamic-e2e.sh，4 场景 + 混版象限共 19 子场景，AVD 自举/真机/精确 deferred 三形态）→ BF011 接入现有 CI（ffefc8f）。
- 全量 CI 守卫升级 12 步形态：新增步骤 [11] r009-dynamic-e2e（run_e2e_step 复用 deferred 协议：exit 77 + stdout 精确 `XLF_DEFERRED:device_required` 留痕放行、不精确 FAIL 透传）与 [12] r009-coverage；E2E 形态报告改数组累积两腿独立；快照守卫终局比对迁至 12 步后（三包 lock 字节 + override 三态不变量运行时实证）。
- BF011 攻坚留痕（11 次正式尝试全记录于 attempts-disposition）：环境脚本缺口（1）/合同红态（3）/宿主负载 flaky（4）/热节流（5）/冷机（6）/SSE 404 偶发 1 例未复现（8）/AVD qcow2 数据分区累积耗尽顶满 6GB 致 INSTALL_FAILED_INSUFFICIENT_STORAGE（9，擦覆盖层修复实锤：mixed-version 象限 19/19 全过）/run_bounded 孤儿 watchdog sleep 持管道写端挂死 tee 74 分钟（9，编排层改文件直连重定向）/绿态首触断言正则空格笔误（10）；环境级两坑已固化项目 memory。
- 回流项（记录在案）：R-A GitHub runner 无 python/.venv，步骤 [12] 在 runner 显式红（workflow venv 自举或 PYTHON_BIN 回退，尽快排期）；run_bounded 孤儿 sleep 根治（watchdog 进程组/exec sleep，ci/r009-dynamic-e2e.sh 属 BF010 交付物）。
- visual-verify 接入状态：R009 全部 14 任务无 domain=ui（协议/中心/SDK/e2e/CI 编排），visual-verify 全部不适用；独立 collector（collectors/flutter/）仍未接入，与 R002-R006 同作后续技术债。
## 2026-12-02

- 归档 R008 `central-hub-basic`：中心 hub 基础设施全量落地——Python 真实 WebSocket 中心（websockets，`--port 0` 动态地址 + HUB_READY 协议）+ MCP 会话层（stdio bridge、双会话绑定实例、binding_epoch 竞态防护、动态工具视图实时刷新）+ 三端原生注册（Kotlin JVM driver、Android Flutter plugin 双 applicationId 宿主、registryRevision 状态同步）。
- 28 项任务全 verified commit：协议 fixtures 跨语言真相源（BF001-BF003）→ 中心 server/registry/session（BF004-BF008）→ Kotlin HubClient/HttpTransport（BF009-BF011）→ 授权体系原子删除迁移（BF015/BF019/BF021，websockets/okhttp3/gson 依赖声明同步）→ 真实跨栈验证链（BF024 Flutter 驱动协调器、BF025 MethodChannel 双引擎生命周期、BF016 ci/r008-hub-e2e.sh 跨栈 e2e、BF017 全量 CI 纳入 + plugin 隔离步骤 + 三包快照守卫）。
- 全量 CI 守卫 ci/ci-check-all.sh 升级为 10 步形态：步骤 [3] 改 BF027 隔离 helper（真实工作区 pubspec override/lock 结构性零写入 + 快照守卫分级断言）、新增步骤 [10] 跨栈真机 e2e（deferred 精确协议 77+字节匹配、三形态 stdout 回放）；`bash ci/ci-check-all.sh` 一条命令复现全部套件与端到端验收。
- 测试与债务：python 413+ 全量绿、Kotlin/Dart/Android 各栈零回归；执行期发现并修复零依赖门三处白名单失同步（f833b32）与 fvm engine cache 缺失（环境）。visual-verify 接入状态：R008 全部 58 任务无 domain=ui（协议/中心/驱动/CI 编排），visual-verify 全部不适用；独立 collector（collectors/flutter/）仍未接入，与 R002-R006 同作后续技术债。

## 2026-09-04

- 归档 R006 `android-plugin-auth-policy`：插件装配 API 补上授权策略维度——「授权是装配时决策（assembly-time decision），不是插件实现细节」；消解 Android 插件宿主与纯 Dart 宿主授权行为不一致（插件曾无条件内置 authManager，业务不接授权 UI 时请求挂起 pending）。
- Kotlin 装配层（BF001）：`plane.start` channel 可选 `authPolicy` 参数（"default"/"auto"/"none"，缺席=现状 0.5.1 逐字节兼容）；`PluginDebugAuthManager` 构造追加 `autoApprove` 标志（既有调用零破坏）——auto 下 `/auth/request` pending 落库后即时 approve（复用既有签发，审计通知仍发，nonce 重放幂等）；none 下 `PlaneCarrier.mount(..., null)` 走 core null 放行（与纯 Dart 宿主同构，`/hello` 无 `authRequired`）；非法值 launch 前 fail-fast `invalid_arguments`（plane 不启动不静默回退）；JOIN 分支不重建（策略 start 后不可变）。JVM K1-K8 新 8 用例，全套 89 tests 0 failed 零回归。
- Dart API 面（FF001）：`AuthPolicy` enum（`defaultPolicy` 避 Dart 保留字，wire 层仍 "default"——D7 两层映射）+ `start(authPolicy:)` collection-if 透传（null 不进参数表）+ 包导出 + alignment test 扩展（4 常量+错误码与 Kotlin 逐字对齐）；README 英文节 + 包内新建中文 GETTING_STARTED。68 tests 0 failed 零回归。
- 跨栈 e2e（BF002）：fork R004 脚手架 + `R006_AUTH_POLICY` 编译常量独立 driver（example 树外，bogus 场景经裸 channel——enum 不可构造非法值）+ 纯 urllib 断言 E1-E6（auto 直连链/Bearer 200/冷重启持久化/none 无 authRequired 主断言/非法值双断言/default 回归）；真机 23116PN5BC 不在场 deferred 双写 device_required（设备在场时重跑同一命令回收）；pytest 391 passed 零回归。
- 宪法修订（design architecture_md_updates 兑现）：`architecture.md` 鉴权节增补授权门分层条目——core 强制提供授权门与路由拦截（不变量，原句保留）；装配策略（default/auto/none）是宿主经插件 API 显式声明的安全决策权，缺省 secured。`none` 不违宪（core 能力未削弱，策略显式可审计）。
- 决策要点：三值 enum 非 bool（auto 是真实中间态，D1）；auto 审批在 Kotlin 侧（Dart 轮询违背零配置，D2）；拒绝 dev-only 门禁（debug 包可连生产环境，显式声明即审计点，D3 吸收 W2）；fail-fast 双保险（Dart ArgumentError + Kotlin invalid_arguments，D5）；python 401→request→poll→claim 编排归 e2e 脚手架不动 mcp_plane 库（D6 吸收 W1）。
- visual-verify 接入状态：R006 无 UI 面任务（纯装配层/API 面/脚手架），visual-verify 全部不适用；独立 collector（collectors/flutter/）仍未接入，与 R002-R005 同作后续技术债。

## 2026-09-01

- 归档 R005 `dart-plane-token-persistence`：R004 持久化的 Dart plane 补齐——iOS 模拟器/纯 Dart 宿主路径获得与 Android 原生 plane 同构的「授权弹窗只弹第一次」体验。
- dart core 新增 token 存储管理（BF001）：`DebugAuthStore` 抽象恰 5 方法 + `InMemoryDebugAuthStore`（map 键=tokenHash）+ `FileBackedDebugAuthStore` 装饰器（惰性 load/损坏回退空不抛/过期行 load 丢弃不回写/tmp+rename 原子写）；sha256 纯 Dart FIPS 180-4 手写（零新依赖红线，`debugAuthTokenHash` 公开别名）。
- example 接线（FF001）：`AcceptanceDebugAuthManager` 构造接受可选 store（缺省 InMemory）+ 校验路径 hash 索引化两处 + TTL 默认 15min→7d 对齐 R004；持久化挂载在 main() 装配层（DEC-R005-006：widget 测试 fake-async 无引擎插件,path_provider await 永不完成,实证后移出 startDartPlane）；expireToken 内存旁路 `_expiryOverrides`（DEC-R005-005,不混淆 expired/revoked 语义）。
- 集成测试（BF002）：iOS 模拟器 I1-I5 端到端（simctl terminate/relaunch 冷重启主断言：旧 Bearer /hello 200 authStatus=authorized 零弹窗；损坏文件自愈；TTL 604800s 窗口断言；wire 回归）；pytest 入口 endpoint 双通道 + session fixture skip 模式；驱动脚本 deferred 契约（模拟器不在场 device_required 白名单）。重跑复现 I1-I5 全 PASS;pytest 391 passed 13 skipped 0 error。
- 与 Kotlin 侧差异点（有意）：过期行 load 时丢弃且不回写（Kotlin 清理时回写）——I4 过期断言码因此为 invalid_token（load-discard 语义等价,已批准偏离）。
- visual-verify 接入状态：R005 FF001 domain=ui 但为纯接线任务（无新 UI 面,复用 R002 标识），visual-verify 不适用豁免；独立 collector（collectors/flutter/）仍未接入,与 R002/R003/R004 同作后续技术债。
- 归档 R004 `token-persistence`：token 生命周期从进程生命周期升级为跨进程持久化,授权弹窗只在首次出现(app 冷重启/覆盖安装/python 重停/token 过期不再人工介入)。
- app 侧(Kotlin plugin)`FileBackedPluginDebugAuthStore` 装饰器:hash 记录落 `filesDir/debug_auth_tokens.json`(tmp+rename 原子写,损坏回退空,过期清理回写);`onAttachedToEngine` 惰性升级 InMemory→FileBacked 零拷贝迁移;红线:明文 token 永不落盘(pending 组纯内存透传)。
- python 侧 `FileTokenProvider`(`~/.debug-control-plane/tokens.json`,os.open 0600 绕 umask + os.replace 原子替换):claim 自动落盘,Bearer 自动复用,401 三码(token_expired/token_revoked/invalid_token)联动清行;main() 注入。
- token TTL 默认 1h→7 天(`DEFAULT_TOKEN_TTL_SECONDS=604800` 挂 PluginDebugAuthManager.companion,显式 ttlSeconds 通道语义不变)。
- 验收脚本 fork R003-BF008 → R004 test-override 副本:uninstall 仅 `DELETE_AND_REINSTALL=1` 逃生门执行,安装统一 `install -r`,APK 未变快速路径保留(压制 HyperOS 安装弹窗与 auth 弹窗机制分工写入注释);端到端 runner 6 用例 + deferred 契约。
- iOS 模拟器集成验证(iPhone 16e 真实 Dart plane):BF001 全链路 4/4 场景 pass(授权落盘 0600/新进程免授权/过期清行+401 联动/wire 回归)+ 既有验收集 4 passed 零回归;FF001/FF002(Kotlin)iOS 无代码路径,android JVM 81 用例覆盖。
- 真机 deferred 债务:e2e 用例 1/2/3/6(设备 23116PN5BC 在场时经 `.dev-flow/R004/test-overrides/R004-BF002/integration-android.sh` 回收,用例 6 需 `DELETE_AND_REINSTALL=1` 单独轮次)。
- visual-verify 接入状态：R004 FF001/FF002 domain=ui 但为纯持久化/常量任务(无新 UI 面),visual-verify 由 evaluate subagent 以 DEFERRED 判定(无视觉面可采集);独立 collector(collectors/flutter/)未接入,与 R002/R003 同作后续技术债。

## 2026-08-27

- 归档 R003 `capability-scope-split`：capability 注册引入 app/page 双 scope 模型,page 级生命周期(进入注册/离开释放/gone 后 410 + refresh 提示)四端落地。
- 三方同构 scoped key:Kotlin `BridgeCapabilityIdentity` = Dart `_ScopedCapabilityKey` = Python `ScopedCapabilityKey`;scope 元数据镜像进 `/hello` `registeredCapabilities`(scope/pageId/scopeRevision)。
- scoped selector dispatch(`X-DCP-Capability-Id`/`Scope`/`Page-Id`/`Revision` 头):page gone 后带 selector 调用 410 `page_capability_gone`,无 selector 404;scope 过滤转发与陈旧工具刷新。
- 验收 app 新增 Page Scope Demo(page A/B 独立 route,AndroidNativePlane bridge 复用 host 真实注册,非 Android 走降级 demo channel 演示失败路径)。
- ci-check-all 新增 [9] r003-scope-cross-stack 步(存在性断言 + dart/python 定向回归);Android 真机三阶段验收脚本落地并完成真机回收(Xiaomi 14 Pro/Android 16:集成测试 8/8、三阶段 dump 语义、410 gone HTTP 直证)。
- visual-verify 接入状态：R003 ui 任务（FF001/FF002/FB001/FB002）以 Flutter widget 稳定标识 + 真机 uiautomator dump 三层证据为主（baseline owner R003-BF008 已真机回收）；独立 visual-verify collector（collectors/flutter/）未接入，FB001/FB002 visual_verify_status=UNCERTAIN → 由真机 dump 结构证据闭环，collector 接入作为后续技术债（与 R002 同）。

## 2026-08-25

- 归档 R002 `flutter-auth-acceptance-app`：新增 Flutter 真实宿主验收 App，覆盖 App 侧授权弹窗、状态控制、请求日志和固定测试 capability。
- 补齐电脑端 Python acceptance runner 与 Android 真机 plugin/native bridge 验收路径，区分 setup failure、denied、expired、invalid token 与成功授权路径。
- 完成 `0.3.0` 四端发布：JitPack Kotlin、pub.dev Dart、pub.dev Flutter plugin、PyPI Python，并验证 main/tag CI 与 JitPack/pub/PyPI 可用。
- visual-verify 接入状态：R002 UI 任务仍以 Flutter widget/integration 稳定标识和人工真机证据为主；独立 visual-verify collector 未接入，作为后续技术债。

## 2026-08-20

- 初始化 xlfoundry runtime 软链、Codex 引导文档和代码地图。
- 补齐 `.dev-flow` 全局配置、架构宪法、功能地图和摘要。
