# 只读工作区基线实验（未接入正式门禁）

`baseline.py` 在不修改 index 的前提下读取 index 原始内容，并对 Git 跟踪文件及非忽略的未跟踪文件采样。它不调用 `git diff`；遇到特殊 index 标志、非普通文件、目录符号链接或观察到的漂移会报错。重复采样只能发现部分漂移，不能证明事务原子性。被忽略文件不在范围内，实验不能作为提交授权、无损恢复保证或 BF018 通过证据。

`python3 -m unittest -v test_baseline` 于 2026-11-28 在本目录运行，9 项通过；使用真实临时 Git 仓库验证部分暂存、linked worktree、clean filter 不执行、特殊索引标志、父目录替换、文件变更和大文件流式哈希。独立审查 `/root/r008_gate_repair/baseline_review` 已复现并确认修正 clean filter 执行、assume-unchanged 漏报及部分父目录替换问题；最后加入的大文件流式处理还未独立复审。

当前正式工作流仍缺 gate 快照与回执绑定、prepared/sealed 恢复、保护用户暂存的完整事务、隔离提交和 checkpoint 冷恢复。本实验未被调用以推进 BF018，未修改真实仓库 index，也未操作 Android 设备。

开发过程中曾以早期版本采集本工作区一次，随后发现在启用 Git clean filter 的配置下早期版本可能执行 filter。只读核查当时未发现当前仓库配置 `filter.*`、仓库 `.gitattributes` 或 `core.attributesfile`；这不能证明不存在配置竞态。那次临时基线已删除，后续不再用实验版本采集真实工作区。
