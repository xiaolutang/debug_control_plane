# R009-BF014 裁决点记录（adjudication record）

四字段：provider=direct_subagent, subagent_role=xlfoundry-implementer,
execution_id=xlf-subagent:R009:execute:BF014:impl:01, isolation=direct_subagent。

对标合同：`.dev-flow/R009/contracts/R009-BF014.md`（agreed）。运行数字以同目录
`summary.json` / `summary.md` 为准（判定行是 AC 裁决的事实源，非 exit code——
合同已确认风险点 1）。

## 1. 基线（裁定 1，沿用不重裁）

- a55d907ffc33f812e7015e49323468f398a4d0e8，BF013 合同裁定的 R008 最终验收
  唯一可验证 commit，本任务独立复跑四要素验证链：`git cat-file -e` 通过；
  subject 精确含「chore(流程): R008 central-hub-basic 归档（28/28 verified）」；
  `merge-base --is-ancestor` 退出 0；`--is-shallow-repository`=false。
- 求差对象=工作树（与被 rsync 的树同源）；HEAD SHA 与 porcelain 摘要记入
  summary.json（`head` / `working_tree_status_porcelain` 字段）。

## 2. 四端范围与分母快照核对（裁定 2/3）

- 端范围：python=`python/debug_control_plane/**/*.py`、kotlin=`kotlin/src/main/**/*.kt`、
  dart=`dart/lib/**/*.dart`、flutter=`flutter_debug_control_plane/lib/**/*.dart`。
- `--diff-only` 干跑（采集前）与 `git diff --numstat` 交叉核对一致：
  python 4 文件 +697（mcp_session 245 / protocol 67 / registry 173 / server 212）、
  kotlin 2 文件 +397（ControlPlane 184 / HubClient 213）、dart 0、flutter 0、
  carve-out +20；五生产树零未跟踪文件。与合同 Task Reference 起草盘点逐文件一致。
- 排除清单（测试/检具/构建脚本不入分母）落在 summary.json `exclusion_list`。

## 3. carve-out：plugin android Kotlin（裁定 4，待验收裁判确认）

- 范围 `flutter_debug_control_plane/android/src/main`，R009 delta +20 raw。
  逐行明细由 summary.md「Carve-out」节自动生成（file:line + 原文）。
- 论证（合同裁定 4 + 评估方 Q4 独立复核接受）：该目录是 standalone gradle 模块
  （root settings.gradle.kts 只 include(":kotlin")），写集内 kotlin/build.gradle.kts
  的 JaCoCo 报告面物理上不含它；flutter test --coverage 在 Dart VM host 运行不加载
  android Kotlin；为它加采集须改 flutter_debug_control_plane/android/build.gradle.kts
  =写集外越权。行为保障由 BF006 plugin JVM 套件（非覆盖率口径）承载。

## 4. 空分母声明（裁定 5，待验收裁判确认）

- dart 与 flutter（lib 口径）added 行集为空（见上分母快照；tasks.md 剩余任务
  文件清单不含两 lib 生产面——合同评估方 Q5 已核为确定性前提）。
- 语义：非 0%、非 100%、不计入比率；两端套件仍在采集链内真实运行并保留原始
  LCOV 报告；脚本整体 exit 0 条件=非空端全 PASS + 空端声明齐备。声明原文见
  summary.json `ends.{dart,flutter}.declaration`。
- 设备缺席零 deferred：四采集器全 host 侧，无设备腿。

## 5. pubspec 两文件零 delta（裁定 6）

- `dart/pubspec.yaml` 与 `flutter_debug_control_plane/pubspec.yaml` **零改动**：
  `flutter test --coverage` 是 flutter 工具内建 flag（输出包内 coverage/lcov.info），
  不需要任何 pub 依赖；两包 dev_dependencies 已具 flutter_test（合同 Q6 复核）。
  LCOV 归一只用标准库解析，无需 coverage 包。写集=允许触碰面而非必改面。
- `git status` 可佐证两文件无本任务改动。

## 6. 隔离工作区机制与环境接线（已知约束 4/5）

- 机制复制（非复用）自 ci/r008-local-flutter-test.sh :66-78：rsync 五目录 +
  同款排除清单 + pubspec_overrides.yaml（dependency_overrides path ../dart）；
  helper 只读——其 EXIT trap 会删工作区使报告无法收割（合同 Q7 复核）。
- 收割形态：python coverage.json 直接写 evidence/raw；JaCoCo XML 与两份
  lcov.info 在清理前从工作区拷出；清理为 EXIT trap（finally 语义）。
- Python 端遮蔽：`PYTHONPATH=<ws>/python` 前置（PathFinder 先于 venv 的
  editable meta-finder）+ 报告自检——coverage.json 内被测包文件路径必须位于
  工作区前缀下，否则显式失败（防静默错树）。
- Kotlin 端：`HUB_TEST_PYTHON=<repo venv 绝对路径>`——工作区无 .venv（rsync
  排除），build.gradle.kts :79-81 对含 `/` 的值 resolve 直通绝对路径。
- Flutter 两包：`fvm`（3.44.4 stable）显式调用；`R008_PUB_OFFLINE=1` 默认
  （pub cache 已含依赖），可外部覆盖为 0 放开网络。
- **接线补全（attempt1 发现）**：python/tests/test_hub_protocol_fixtures.py:16-18
  以 `Path(__file__).parents[2]` 定位仓库根并读 `PROTOCOL.md` 做文档-fixtures
  一致性断言。首次 smoke 该文件 4 测例红；仓库树同文件复跑 12/12 绿——归因为
  采集环境接线缺口（工作区缺该根级单文件），非他人 WIP、非写集破坏。修复=
  rsync 追加 PROTOCOL.md 单文件（只读复制，仓库文件零触碰）。attempt1 日志保留：
  `.dev-flow/R009/evidence/R009-BF014-smoke.attempt1-wiring-gap.log`。
- **attempt2（他人 WIP 中间态，未做任何删/跳）**：并行任务的未跟踪文件
  `python/tests/test_r009_flutter_dynamic_e2e.py` 在采集快照时刻处于语法中间态
  （`await` outside async function），collection 中断。仓库树同命令复现同一
  collection error——归属他人 WIP（合同风险 7 纪律：如实失败+区分归属，不删/
  不跳他人测试，写集零测试文件）。处理=操作层自动重试管道（轮询仓库树套件
  恢复健康后重跑），检具脚本语义不变。日志保留：
  `.dev-flow/R009/evidence/R009-BF014-smoke.attempt2-wip-collection.log`。
- **attempt3-5（计算段自身缺陷迭代，采集链四端全程真实绿）**：三次的采集
  （pytest-cov / jacocoTestReport / flutter test --coverage ×2）全部真实完成且
  四端套件绿，失败均在本脚本的报告键归一化——(a) pytest-cov json 的 files 键
  实测为 **cwd 相对键**（`debug_control_plane/...`），首次实现误按绝对路径处理
  未归一为 repo 相对键；(b) 修复时旧自检段残留（对归一后键错误要求绝对前缀）。
  期间文件级存在检查（评估方 Q9 建议项）两次显式拦截静默错配——按设计工作，
  未产生任何错数。最终形态：loader 内对**原始键**做双形态自检（绝对键须工作区
  前缀；相对键不得以 `../` 逃逸 cwd——editable 劫持特征），归一后键用于求交。
- **正式 override attempt1（kotlin 套件 flaky，复跑通过）**：UriProbeTest.
  trailingSlash_systemRouteEquivalent 1 failed（177 passed）——该测试起真实
  HTTP transport（时序敏感）；归属判定：文件无 WIP 修改（git status 干净）、
  仓库树单独复跑该类 4/4 绿、此前同条件（同带 JaCoCo agent）四连绿——非本任务
  写集引入、非确定性环境抖动。按合同预算条款「失败复跑记录」处理：失败日志
  存档 `.dev-flow/R009/evidence/R009-BF014-integration-cross_stack-test.attempt1-
  flaky-uriprobe.log`，复跑 PASS（判定数字与 smoke 完全一致）。
- smoke attempt 全记录见 `.dev-flow/R009/evidence/R009-BF014-smoke-attempts.txt`
  （attempt3-5 记录于自动重试管道；attempt6=正式 smoke，exit 0）。

## 7. JaCoCo 增量证明（范围内第 1 条）

- kotlin/build.gradle.kts 改动面=两处增量：plugins 块加 `jacoco`（core 插件，
  随发行版分发零网络）+ `tasks.jacocoTestReport { dependsOn(test); xml/html 必开 }`。
  既有 test task（systemProperty/addTestListener/HUB_TEST_PYTHON 解析/useJUnit/
  testLogging）零修改；发布配置（maven-publish/JitPack）零触碰。
- 零扰动实证（接线后）：`./gradlew jacocoTestReport --dry-run` 依赖链正确
  （:test → :jacocoTestReport）；`./gradlew build` 全绿（BUILD SUCCESSFUL，
  16s）且**不触发** jacocoTestReport——既有入口行为不变。
- 边界如实记录（summary.json boundary_notes 同款）：apply jacoco 后 test task
  每次运行会产出观测性 agent 数据 build/jacoco/test.exec——不改变任何测试结果、
  不进入发布产物；XML+HTML 报告仅在显式调用 jacocoTestReport 时生成。

## 8. LCOV import 闭包边界（评估方 Q9 / 已确认风险点 2）

- LCOV 报告面=测试 import 闭包：未被任何测试 import 的 lib 文件不出现在
  lcov.info，其 added 行会静默漏出分母（比率虚高方向）。本任务不可达（dart/
  flutter 两端 added=0）；两个非空端工具原生无此缺口（coverage.py `--cov=<pkg>`
  source 模式含包内全部文件；JaCoCo 报告含全部编译类）。
- 已实现文件级硬化（写集内自由度，评估方建议项）：非空端 added 文件若不在
  工具报告中→显式失败（`missing from the tool report — NOT silently dropped`），
  而非静默缩小分母。后续 RC 复用本脚本形态时该检查自动生效。

## 9. gradle daemon 卫生（BF013 metaspace 先例沿用）

- 采集前后 `./gradlew --status` 检查（本任务期间单 daemon IDLE 8.14，未观察到
  metaspace/OOM 征兆）；工作区采集单 workspace 串行，未并发多 workspace；
  失败重试按 attempt 记录（BF013 attempt2 先例语义），不静默拆步骤。
