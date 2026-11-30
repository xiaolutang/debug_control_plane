# R008 原生方向规划独立审查 07：FAIL

不得直接恢复执行。分析与设计放行前置匹配，manifest revision 12 / digest `5dd3876cb3c6220f9a5d20396fed089a1e1afd690db6be490b2c7056fa0c809c`，validator valid；被审 tasks SHA `9b0908e431595a9563130679c89871d7da8beb961866d2b3930952f7f9dd112d`，后端/客户端/测试设计 SHA 分别 `73642bf657829d44bcc824d8e6b03d634a2464a514ac51ce7a3c33afa4968c15`、`3938e68b143d65151d3a46d680f6f036c4f0b8aaf2d89d8f0eebd2867cde0644`、`fc00f7f6d94347b95765398406648ae57923a513c80a311c9560c80992c4441d`。计划已修订，此结论不放行新内容。

独立证据：`isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-plan-review`、`execution_id=xlf-subagent:R008:plan-review:07`、`skill_loaded=false`、`degraded=false`。

| 检查 | 结果 | 要点 |
|---|---|---|
| A1/A2 | FAIL/FAIL | BF012/BF025 的关键验收缺失；BF024/BF028/BF010 测试调度错误或缺入口。 |
| A3 | PASS（静态） | 28 项显式依赖无环；旧 checkpoint 不匹配。 |
| A4/A5 | FAIL/PASS | BF018 缺原生连接和共享 owner 宪法验收；依赖已说明。 |
| A6/A7/A8 | FAIL/FAIL/FAIL | 双 engine、注册代次、真实设备驱动、双应用及协议消费描述不足。 |
| Coverage/Package | PASS/PASS | 15 项能力声明覆盖、manifest identity 匹配；不证明实现。 |
| B1/B2/B3/B4/B5 | 3/3/2/2/2 | 功能、验证、checkpoint 及真实 Android 双向控制需补齐。 |

必须修复：BF024 使用 integration/flutter 和设备专属 override；BF028 指定独立 Android plugin 的 unit override；BF010 依赖隔离 helper 并创建 override；BF018 增原生连接与共享 owner 宪法验收并重新过门；审查通过后安全重建 28 项 checkpoint，保留 BF018 in_progress 和旧历史；BF012/BF025 把事件 token、双 engine、最后引用屏障写入验收与测试字段；BF024/BF016 规定实际电脑—设备双向控制、ready、超时、两个 applicationId、映射和清理协议；BF001/BF016 清除旧 Dart 第三网络对端表述。主会话据只读报告持久化。
