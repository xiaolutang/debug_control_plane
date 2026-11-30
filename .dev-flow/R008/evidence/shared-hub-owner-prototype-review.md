# 共享 hub owner 隔离原型：尚不可用于产品

本目录的 `shared-hub-owner-prototype.kt` 与测试是隔离副本实验，未接入真实 plugin。六项替身测试通过，覆盖同配置共享、配置冲突、重复启动、并发创建、关闭期间拒绝加入和启动失败清理；测试结果见同目录 XML。这不证明双 engine 或真实中心问题已修复。

独立审查 `/root/shared_owner_prototype_review` 结论：不得进入产品。阻断包括：仅用 engine 字符串释放引用会让旧 stop 错误释放同名新操作；最后关闭在取消或失败时没有可观察恢复路径，重复 stop 可能提前返回；缺真实 handler 租约确认屏障、独立 plane/scope、service 所有权及 epoch/operationId/generation 事件隔离；启动失败清理在锁内等待可能无限阻塞。工厂部分分配后抛出也缺清理契约。应以不可复用 lease 精确释放，将关闭操作与调用者取消解耦，提供明确 pending/恢复状态，并接入现有 plugin 和真实中心测试后再审查。

测试完全在 JVM 隔离副本中执行，没有操作 Android 设备；R008 BF018 的正式提交门禁和 BF028 实际任务都尚未完成。

## 第二版隔离原型

`shared-hub-owner-v2-prototype.kt` 引入独立的操作 lease、调用方取消不直接中断的关闭任务、失败清理和可观察的 PENDING。独立复审发现启动失败清理不可访问、重复 stop 非幂等及无限等待；随后补充恢复入口、终态记录和有界等待。再审发现清理重试缺代次隔离，因此补充不可复用的 cleanup token，并增加旧 token 遇到新连接关闭的回归用例。对应 `shared-hub-owner-v2-prototype-test.kt` 最近运行 9 项通过，结果见同目录 XML。

仍未解决：启动回复丢失的 operationId / resolveOrAbort、factory 部分分配抛错的所有权、可能阻塞的 factory/start、结果未知时安全重试的明确契约、真实 plane 和独立 scope、service-owned 管理权、handler 在途确认屏障、状态事件隔离以及真实 plugin 接线；最新修改尚未独立审查。该原型不应进入产品，不代表已修复或完成验收。

后续独立审查发现启动操作恢复在关闭中会返回旧 lease、失败清理状态与中止混淆。原型补充 operation 标识、结构化恢复状态、未知关闭默认不重试、关闭期间拒绝旧操作，以及不可复用的 engine 对象和退场时回收操作记录；独立审查确认关闭竞态、字符串入口和进程内顺序重建 epoch 的修正。隔离 JVM 曾有 21 项通过；最新添加阻塞 factory 的测试后，直接 Kotlin 编译器/JUnit 运行 **22 项、1 项失败**：工厂在持锁时阻塞会导致其他 engine 的解析请求超时。当前源码和测试文件是这次失败版本；旧 XML 属于之前九项测试，不代表当前版本的结果。

直接测试脚本 `shared-hub-owner-v2-direct-test.py` 使用本机临时缓存和隔离源码的绝对路径，属于本次环境的实验入口；它不需要访问设备或发起提权。工厂阻塞、部分分配失败、逐次失败重试语义、真实 plane、service 所有权、handler 屏障、plugin 与 owner 的 epoch 统一和真实插件接线仍未解决。不得把原型测试当作真实中心或设备验收。

## 锁外启动候选

独立代理的 `shared-hub-startup-prototype.kt` 把工厂及启动放在锁外，并用 `shared-hub-startup-prototype-test.kt` 在沙箱内通过 10 项替身测试；源码 SHA-256 `20df7419af847fd49c40adfcecbcb855ddf3837a596e284579868f3b0e5ad69a`，测试 SHA-256 `39d226289a91a7d275cafbbddd8ebc6f9332005c19f81d524bc3433ffee2a1ea`。独立审查 `/root/startup_candidate_review` 判定不可接入：最后 release 在资源关闭前误报 Stopped、关闭缺有界等待及恢复，pending 启动时 engine 退出仍可能在工厂返回后复活连接；真实 handler 屏障、service 权限和插件 epoch 尚未实现。已安排修复并补并发测试，不视为产品修复。

随后候选已修订：关闭使用独立任务与有界等待，超时保持 Closing/PENDING；仅明确可重试的关闭结果重试。取消 pending 或 engine 退场后，迟到工厂返回的资源不提交 lease。该版本源码 SHA-256 `c52869d6b829fd2e2d2f293699de181892e5524b47bb2397c1809c595d86d96a`、测试 SHA-256 `8640f05e405cf97b3415bccbc4119330066e87f3525e56f3ef0b2574bc57cd1d`，直接编译器/JUnit 在沙箱内 16 项通过；真实 plugin、在途 handler 屏障、service 权限与唯一 epoch 尚未接入。

该 16 项版本的独立复审指出无 lease 的清理无法重试、检查持有者到同步 start 之间存在取消竞态。现已再次修改，保存的源码 SHA-256 为 `b9186a85eee7e21c15dbcc997863af5fb84daa0f251850a4dd48aa8cd3b128e0`，两份测试及直接测试入口同存本目录，沙箱内 22 项通过，正在独立复审。同步 start 一旦开始仍可能产生副作用；新候选只将结果隔离并在其返回后清理，不保证撤销已发起操作。上述产品接线和验收仍未完成。

该 22 项版本的独立复审另复现 factory 抛 `AssertionError` 等 `Throwable` 时，后台协程退出但操作永久停在 Starting；工厂可能已分配资源，不能把状态未知当作清理成功。已安排补测试和处理。此前的 22 项测试不能证明此异常路径或真实插件验收通过。

后续隔离候选将工厂未返回资源时的普通异常与非致命 `Error` 标为所有权未知，保留清理令牌并隔离后续启动；不假报清理成功。只有工厂明确声明部分资源已清理时才进入已清理状态。最新源码 SHA-256 `dad7002a35a905a4d58a23bd8c21d66411e2003ae4fa2797c46ee768489a3623`，三份测试同存本目录，沙箱内直接编译器/JUnit 29 项通过，正在独立复审。未知所有权的宿主确认与冷恢复、真实插件和设备验收仍未完成；VM 致命错误及 ThreadDeath 不承诺进程濒死状态持久化。

独立复审 `/root/startup_candidate_review_04` 确认异常状态处理，但用隔离接口测试复现 handler 尚未确认完成时最后 release 仍关闭资源并返回 STOPPED；该反例不是实际 Flutter engine 复现。真实 plugin、统一 epoch、service 所有权和 handler 确认屏障仍未接入，候选不可用于产品。已安排补屏障模型和并发测试。

随后隔离候选加入 handler 确认屏障：先隐藏 lease、拒绝新调用，未确认时返回 PENDING；显式完成或经可信校验确认执行环境终止后，才允许最后资源关闭。最新源码 SHA-256 `052b7efdb43de04f0cc09e9abfef18dfe95ae8bca23fd913f3ff0295756a3a56`，四份测试及入口同存本目录，沙箱内 33 项通过。独立审查正在进行；初步发现 handler 租约目前依赖 hub lease，尚不能覆盖 Flutter 先注册后启动或独立 legacy HTTP 执行，真实 channel、service 所有权、统一 epoch 和执行环境终止证明均未接入。以上仍是替身模型，不代表产品修复或设备验收。

独立审查 `/root/startup_handler_review` 复跑 33 项通过，并新增两项失败反例：将其他 owner 已完成的 lease 或 cleanup token 传入时，候选错误返回 STOPPED 而非 STALE；未观察到错误 owner 的资源被停止。已安排先校验 owner 归属并补测试，同时将 handler 租约从 hub lease 解耦；当前候选仍不可接入产品。

随后候选校验跨 owner 的 lease、token 和 registration 归属，并将 handler 归属改为 engine 的独立 registration，覆盖先注册后 startHub 和无 hub 调用。源码 SHA-256 `6e1318b10e6e0ec27a489b6eaaa652ad331f2a133f25688b1bd70d24b19d63f5`；源码、六份测试和实验运行脚本保存在 `shared-startup-39/`，直接 Kotlin/JUnit 沙箱内 39 项通过，正在独立复审。真实 ControlPlane/legacy HTTP 接线、执行环境完成证明、service 生命周期及统一 epoch 尚未完成；最终 hub 关闭期间暂时保守拒绝新调用的真实语义也须审查，不能当作产品修复。

独立复审确认 foreign owner 误报和先注册后启动的模型测试已修复；但新增两项隔离反例表明 A 的最后 hub 关闭时，B 的独立 legacy handler 调用及新页面注册被全局 closing 状态错误拒绝。应区分 hub 与 plane/HTTP 的生命周期和在途屏障，不能只删除检查；当前候选仍未接真实插件或通过验收。

隔离候选随后区分 HUB 和 LEGACY_HTTP 调用，复审确认旧 HTTP 干扰反例通过，但又复现已终止 engine 在阻塞工厂返回后仍得到 lease。更新后的候选同锁排除已终止 engine，强制调用方声明 handler 来源，并为启动回复丢失后的最后关闭提供按 owner/engine 隔离的恢复令牌。源码 SHA-256 `7e4f00adc2e40a2617f5e7044b0aecee332f6e837749a5dd0492b76188681ef7`，源码、测试及入口存于 `shared-startup-51/`；沙箱直接编译和 JUnit 的 51 项通过，正在独立复审。真实 plugin 的可信调用来源、engine 身份绑定、service 所有权及执行环境证明仍未接入；不得据此称产品已修复。

对 51 项候选的独立复审确认旧反例通过，但发现已终止 actor 仍可调用关闭重试。最新隔离候选引入显式 actor 校验与单独的可信宿主恢复入口；源码 SHA-256 `5c589807662d4be0c00bdf85ab0c9a7e580e7101ac5a21d25e58b2a56c77eda7`，源码、测试及入口存于 `shared-startup-59/`，沙箱内 59 项通过，正在独立复审。真实 MethodChannel actor/epoch 与回包过滤尚未接线，不代表产品修复。

对 59 项候选的独立复审确认旧 actor 重试反例已修，但发现 pending detach 回复/令牌丢失后，迟到资源的可重试关闭无法由可信宿主恢复。最新隔离候选在 engine 退场后保留 operation→token 恢复记录，直到清理终态或其他有效 engine 接管后由可信宿主确认回收；源码 SHA-256 `d92b32bf831eb313ab008190e5a49fafb4fa691f3aebc0717a64935d2621c9b5`，源码与测试存于 `shared-startup-64/`，沙箱直接编译和 JUnit 的 64 项通过，正在独立复审。记录只在进程内，真实插件、可序列化身份和跨进程恢复尚未接入，不代表产品修复。

独立复审确认注入可信宿主时可找回丢失 token，并验证 4096 条恢复记录满时不丢失第 4097 条 pending 操作；但无 HostAuthority 的默认构造路径仍有丢回复后无法恢复的反例。必须明确强制注入可信宿主或无恢复能力时安全拒绝 detach，已安排隔离修复；真实宿主持有身份和跨进程恢复尚未证明。

最新隔离候选强制注入非空 HostAuthority，源码 SHA-256 `fc841b419d5edb97e99d3a60be3751f22842b38abf3944d3174e8a76a14aadef`，源码及测试保存在 `shared-startup-67/`。独立复审确认 67 项测试、原丢回复反例和 4096 条容量边界通过，无宿主构造入口被拒绝。该结论仅适用于进程内模型；真实宿主持有 authority、统一 epoch、plugin 接线、service 所有权和重启恢复尚未证明，不能宣称产品修复。
