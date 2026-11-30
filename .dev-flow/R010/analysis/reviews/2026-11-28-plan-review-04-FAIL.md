# R010 规划独立审查 04：FAIL

- Tasks SHA-256：`dbba43c7749184de258c699b7c48adac6e048b482b1b07eb6197dc6ee97ec08e`；manifest revision 13、digest `cf9edfb5b364af0ff554e9d1695c5046930ff44ea3f56484990e16d3c5e63643`；validator `VERDICT: valid`，输入审查前后一致。
- 执行证据：`isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-plan-review`、`execution_id=xlf-subagent:R010:plan-review:04`、`skill_loaded=false`、`degraded_review=false`。

阻断：Apple podspec 文件名与 Flutter 包名不匹配；Windows/Linux Flutter 自动注册所需公开 include、注册符号和 C API 不在严格写集；iOS 的 host 和 target 条件混淆；各新平台缺明确的 v2 codec、dispatch、订阅、outbox、非法帧和双向混版实现及测试落点。A2/A5/A6/A7/A8 FAIL；A1/A3/A4 PASS；coverage 和 package 仅字面 PASS。计划不可入队，修复后重新独立审查。
