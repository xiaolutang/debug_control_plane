# R009 prospective 分析独立审查 06：FAIL

不得发布旧候选 revision 10。source revision 9 / digest `1ce7ee258678c0ad5fab508d8f13a6266c27de920b20c11816e50abc63ba3902` / raw SHA `71ffe08b0adb43f7ada5b9d0c277000176ee3d7c6f166e7b21a690fcaa9a26ad`；旧 target digest `ddcc27cbaf4f0402b512480f4d829cfd6506347b4ed9385e9da255e671435485`。validator valid、两条分析路径及摘要通过，结构有效不代表语义通过。

执行证据：`isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-analysis-review`、`execution_id=xlf-subagent:R009:analysis-review:06`、`skill_loaded=false`、`degraded=false`、`candidate_eligible=false`。

Index 和 S01 为 PASS，integration 为 FAIL；S01 的 A1–A7 全 PASS，B1–B4 均 4/5。高：manifest 的 S01 owners 只列场景而未登记必选 BF205、BF206、BF207，违反 owner 与 coverage 闭环。中：integration 将通知时限、revision 编码及协议全部写为待定，与 slice 已继承的 200 ms、正常条件 3 秒上限、hubProtocol=2 与安全整数约束不一致。修订后须重新冻结并独立审查。主会话据只读报告持久化。
