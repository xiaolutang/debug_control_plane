# Android 插件桥隔离实验，未合入产品

`bridge-experiment.patch` 是对隔离 Android 插件副本的迟到回复实验；直接 Kotlin/JUnit 运行现有插件及新增回归共 31 项通过。它只证明部分取消后迟到回复、错误 engine/registration 和错误回复类型的处理，未完成 unconfirmed 调用安全回收、调用完成屏障或真实 channel 生命周期，不能直接合入。

在同一隔离副本中，双插件 detach 和 stop 回归仍失败：一个插件退出会清除另一个插件使用的 plane。共享 owner、统一 engine 身份、HUB/legacy 路由、可信宿主恢复和设备验收尚未接线。真实本地 hub 网络受沙箱限制未运行；未操作 Android 设备或修改产品工作区。测试脚本含本机隔离路径，仅是本次环境的实验入口。该补丁正在独立审查，不是 BF012/BF028 的正式实现或验收。

独立审查 `/root/plugin_bridge_audit` 新增 5 项失败反例：executor 拒绝后留下未派发的未确认记录；排队调用取消后仍向 Dart 派发；非法结果被当作确认；teardown 或调用方取消会在 Dart handler 实际未完成时使真实 ControlPlane 的页面租约提前释放。仅保留 unconfirmed map 不能建立 handler 完成屏障，补丁不可合入；已安排在隔离副本修复，仍需真实 Flutter engine 验收。

后续隔离修订 `bridge-lease-experiment.patch` 使上轮 5 项及 queued-teardown 反例通过；独立复审又发现小数 epoch 可截断匹配、同时含 result/error 的歧义消息被接受、notImplemented 后未确认记录保留等问题。detach 后旧 bridge 的确认路径、可信终止、记录有界回收、app 级屏障和共享 owner 仍未解决；该补丁不可合入产品。复审不代表真实 Flutter engine 或设备通过。

再复审确认小数 epoch 和歧义结果已拒绝；本机 Flutter 通道源码表明 `notImplemented` 也可能来自已执行 handler 的异常，不能以此证明未执行，候选保持 UNKNOWN 是保守处理。新发现 plugin 的 invoke/state result 将 reqId 强转 `Int`，合法 Long 及非法 Double 均可能抛 ClassCastException；已安排隔离修复。复审补丁 SHA-256 `e6e38d3aadd4a47e1a193dd617af936dbf29c78a99d094072914c214ad6eebbc`；实际共享 owner 和真实 detach 仍未接入。

后续隔离补丁 `bridge-lease-experiment-reviewed.patch` 的 SHA-256 为 `35bee1c4d8f0585ca7382e6cc88dc3c730cc09d93b86437338bdecdd687e5268`。独立复审确认 9 项原审计及 6 项新增审计通过，包括 Long/非法 reqId、双 map teardown 和 notImplemented 保留 UNKNOWN。另发现调用方取消后页面租约可能仍在但 invocation 身份提前移除，迟到 handler 的重入关闭可能误报 unknown；已安排真实 core 隔离测试，尚未证明修复。真实 detach 后确认、未确认资源回收、共享 owner 和双 Flutter engine 仍未完成，补丁不可直接合入。

之后在隔离源码中复现调用取消后的 invocation 身份丢失，并修订 `bridge-lease-experiment-latest.patch`（SHA-256 `c64eb11751986205fb2e2c9d5e03570e532f0ce3e131e98b6fc7e22998b8d87c`）。还确认原始 EventBus 异步订阅存在 start 返回后立即注册可能丢事件的时序风险，另有 `broadcast-startup-experiment.patch`（SHA-256 `8459f9ea38561b343f56983e67f7baf4473b5d0140e94fa9ea7d5e56853e005e`）。隔离源码编译后相关 78 项测试通过，两份补丁正独立复审；真实 detach/宿主终止、app 级屏障和共享 owner 尚未接线，不得作为正式修复或验收。

独立复审 `/root/plugin_bridge_audit` 确认同页重入、跨页等待与 invocation 最终回收的隔离测试通过；先前跨页测试挂起是测试自身 runBlocking scope 的子协程未清理，补测试收尾后原断言通过。广播旧行为诊断在修复候选上按预期失败，不能原样作为新回归；广播正向订阅屏障测试通过。所有测试仍用 fake channel，不证明真实 Flutter detach 或共享 owner 接线。

后续 `owner-integration-experiment.patch`（SHA-256 `abd71e9c0aceaa506b7342fa5502aeca02c2912044f58bfdccc7000a7ff28a76`）在隔离插件副本中连接共享 actor/lease 和 HUB handler 屏障。独立审查 `/root/owner_integration_review` 发现正常 detach 未回收 actor/registration、多次启动停止会耗尽操作记录、plane 替换可能受旧配置映射阻碍、真实 engine 终止未确认时 hub 永久 PENDING，最后 fallback plane 也没有安全回收路径；已安排补真实行为测试和修复。候选不能合入产品，fake transport 结果不等于真实 Hub 或设备验收。
