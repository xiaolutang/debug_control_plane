# R008 提交门禁：隔离证据链实验

**状态：未部署、未授权提交。** 本目录是为复现和审查保存的实验快照，不能传入真实项目根目录运行，不能作为 BF018 提交、更新 checkpoint 或验收通过依据。`untrusted_consistent` 仅表示输入数据通过内部一致性检查，不证明来源真实。

## 代码与测试

- `scripts/xlfoundry_gate_portable_proof.py`：读取已存在的 baseline、gate intent/receipt、end intent/result 和 timing ledger，检查部分对应关系，导出可携带证据；发布使用临时文件、fsync 和无覆盖 hard link。
- `scripts/xlfoundry_gate_baseline_store.py`、`xlfoundry_gate_timing_runtime.py`、`xlfoundry_gate_snapshot_validation.py`：baseline 格式及 runtime 元数据/链接链结构检查。路径重放仅检查记录本身能否自洽，不读取或证明目标文件的真实身份。
- `scripts/xlfoundry_gate_git_provider.py`、`xlfoundry_gate_git_state.py`：实验性 Git 采集。tracked 采集使用 index、HEAD 和工作区原始字节，不调用 `git diff`；合法的换行或编码转换可能被保守判为漂移。证据包内有关 gate 模块的 Git 调用禁用 lazy fetch、fsmonitor、hooks 和外部 attributes；这不是对动态调用或其他工具的完整安全证明。
- `scripts/xlfoundry_gate_git_environment.py` 和 `tests/fixture_git.py` 清除继承的 Git 配置注入环境，禁用 system/global 配置、模板和 hooks；`tests/test_fixture_git_isolation.py` 使用恶意配置在临时仓库验证隔离。此范围仅覆盖本证据包涉及的脚本与测试，仍信任 PATH、Git 可执行文件及运行环境，不能排除所有外部副作用。
- 同目录其他 `scripts/xlfoundry_gate_*.py`、`xlfoundry_task_source_resolver.py` 是测试闭包依赖。`xlfoundry-stage-timing.sh`、`xlfoundry-timing.py` 和 `xlfoundry-commit-gate.sh` 是本次复制的脚本，供测试在新建的临时 Git 仓库中调用，不应替换项目运行脚本。
- `tests/` 是运行和故障注入测试。`fixture_source/` 是测试输入快照；`tests/test_gate_invocation_v3.py` 的 SOURCE 已改为指向它，测试再复制到临时仓库。测试中的任务状态、角色标识和门禁输入是夹具，不证明真实独立角色执行。
- `SHA256SUMS.json` 列出 51 个代码、测试和 fixture 文件的 SHA-256；它不包含本 README 或自身，摘要用于检查快照变化，不是受信签名。

## 复现与已验证范围

在本目录运行以下命令；测试自己创建和清理临时仓库。已验证环境为 Python 3.9.6、Apple Git 2.50.1、bash 3.2.57 和支持 `fcntl`、hard link、`O_NOFOLLOW` 的 macOS 文件系统。`--no-lazy-fetch` 不支持时应失败关闭；未验证其他 Git 版本。

```sh
python3 -B -m unittest -v tests.test_fixture_git_isolation tests.test_gate_runtime_schema tests.test_gate_baseline_store tests.test_gate_timing_runtime tests.test_gate_git_provider tests.test_gate_git_state
python3 -B -m unittest -v tests.test_gate_portable_proof.PortableProofTests.test_real_gate_lineage_export_is_offline_replayable tests.test_gate_portable_proof.PortableProofTests.test_rejects_malformed_runtime_even_with_recomputed_digest
```

2026-11-28 从本目录实际运行：第一条命令 41 项通过；第二条命令的 2 项分别通过。另行运行 collect 的 fsmonitor、lazy fetch 和 clean filter 三项负例，均通过。代码整理前，在隔离源目录运行过 portable 全量 12 项通过，但那次早于后续修订；当前快照的 portable 全量 13 项尚未重跑，不得将旧结果作为本快照全量通过。

## 尚未实现的关键工作

1. **受信来源。** baseline digest 由调用方提供；本地记录或导出包可以被整体伪造后重算摘要。缺少来自实际调度器、不可伪造的独立角色及源文件采集证明，也未将此实验接入生产执行器。现有临时测试使用模拟前序阶段，不证明 BF018 的独立质量链。
2. **完整阶段和 finish。** 当前证据覆盖 gate begin/end 的部分账本关系；尚未验证真实 preflight、contract、implementer、visual、simplify、evaluate 的完整依赖及重试路由，也不完成可信 `finish-run` 和其不可变回执。
3. **prepared/sealed。** 尚未完整实现 v1 规范中的任务源解析、精确来源基数、gate 快照和实际 invocation receipt 的可信绑定、锁内 prepared 写入、finish 后可复核归一化与 sealed 变更核验；不能将 v3 实验 sidecar 当作 v1 记录。
4. **用户暂存与原子提交。** BF018 当前存在部分暂存和未暂存的同路径内容。尚无经过完整验证、能保护这些内容的暂存与隔离 index 构树、HEAD compare-and-swap 发布和失败恢复入口。当前实验不修改真实 index，也不进行任何提交；其他 staging 实验仍可能执行 Git clean filter，不能混入该实验。
5. **冷恢复和 checkpoint。** gate 调用结果未知、sidecar 部分落盘、finish 后 seal 前、提交成功但回填前、metadata/checkpoint 中断等状态尚未由生产运行器完整处理；需真实进程故障注入、精确状态判定、重复调用防护及干净 clone 验证。未知状态须阻断，不得猜测成功或重复副作用。
6. **文件系统与资源边界。** 目录身份检查和故障注入覆盖有限，并不能排除非协作 ABA；发布后目录变化或 fsync 失败可能产生结果不确定状态。代码仍可能完整缓存较大的 Git blob 和证据包，内存上界及大仓库性能未完整验证；忽略文件和环境配置的影响也未完整证明。
7. **交付验证。** 当前 gate、timing 和 Git 测试仅发生在临时 fixture；没有从实际 BF018 完成可信质量门、提交、冷恢复或真实应用验收。R008、R009 和 R010 仍需按各自任务实现、独立审查与验收，真实设备共享时其他终端优先。
