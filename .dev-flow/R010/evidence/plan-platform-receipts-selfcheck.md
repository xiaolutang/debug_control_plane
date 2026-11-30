# R010 平台验收计划自检（未放行）

目标任务清单 SHA-256：`dbba43c7749184de258c699b7c48adac6e048b482b1b07eb6197dc6ee97ec08e`。依据 design-review-09 及 plan-review-03 FAIL 修订；本记录不是独立审查结论。

- 调整 BF012–BF016 为平台配置、驱动、宿主及 CI 的实现和契约检查；真实平台验收由 BF025–BF028 分别执行，BF029 汇总。
- BF023 先交付验证器及后续 override，BF024 在 BF023 正式提交后固定可达的 baseline 和源码投影，平台记录及聚合以同一基线/摘要为前提。任何源码、相关 override 或测试输入变化使旧结果失效。
- BF025–BF028 的固定写集分别包含对应平台 receipt 和三个实际日志；BF029 必须检查四个平台结果完整、一致并核对日志摘要，不允许空测试、模拟替代或缺平台通过。
- 平台构建骨架前置于功能测试；Apple 测试源的 Xcode target 与 Windows/Linux 测试源的 CMake target 写集均列入相应任务。CTest 命令先 configure/build 并启用 `--no-tests=error`。
- 本次机器自检 29 项任务的字段与 DAG，无缺项和环；这不是完整 A1–A8、coverage 或 package gate。未运行平台构建或设备，尚须独立 plan-review；审查通过前不得入队。

## plan-review 04 之后的修订

当前任务清单 SHA-256：`1ff21a336321449dfe0205bdde64176f7babdbb159569709eb3f97de72218ef2`。在本机 Flutter SDK 模板核对 shared Darwin podspec、Windows C API 和 Linux registrar 的命名，并补齐 package 自动注册公开头、符号及写集；iOS receipt 明确 host=Darwin、target=iOS。新增 BF030–BF035 分别落实 Darwin、Windows、Linux 的 v2 codec、真实双向混版、dispatch、订阅和 outbox barrier 测试。35 项任务字段和 DAG 的脚本自检无缺项/环，检查了 codec/dispatch 关键测试词及平台注册契约；这仍不是独立 plan-review，也不证明任何平台已构建或验收。
