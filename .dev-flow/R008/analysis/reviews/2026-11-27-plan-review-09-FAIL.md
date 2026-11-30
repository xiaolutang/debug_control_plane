# R008 规划独立复审 09：FAIL

不得放行执行。Manifest revision 12 / digest `5dd3876cb3c6220f9a5d20396fed089a1e1afd690db6be490b2c7056fa0c809c`；被审 tasks SHA `ae25faab610606af852c790c6acaf9814c5d432273d6e54492b7f6143e3ab03a`，之后已修订。独立审查 `xlf-subagent:R008:plan-review:09`、direct、independent_context、skill_loaded=false、degraded=false。

A1、A2、A5、A6、A7、A8 FAIL；A3 静态 PASS，A4 PASS，coverage 与 package PASS；B1/B2/B3/B4/B5 = 3/3/2/3/2。上轮设备自包含 smoke、双 engine fixture、架构变更后的重审屏障、Flutter embedding jar 均已实质修订。

阻断：BF024 的 smoke 要发送 `snapshot`，但设备控制协议没有该操作，须补齐并覆盖两个 flavor 的构建、安装和 ready。BF025 须把 app build.gradle.kts 纳入文件归属，配置 AndroidX instrumentation runner 和依赖，并指定实际 flavor 对应的 Gradle instrumentation 任务及设备。28 项新计划通过审查后仍须按规则重建旧 27 项 checkpoint，保留 BF018 历史。主会话据独立只读报告持久化。
