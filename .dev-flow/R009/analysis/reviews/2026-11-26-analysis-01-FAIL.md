# R009 独立需求审查 01

结论 FAIL。manifest revision 2 digest `a21587f38b63361acaee1e7cb5a53b3b0928e017c27392d0e8c060f20f7f214a`；validator valid、2 paths / 2 digests。Index 与 Integration PASS，Slice FAIL。

- A2/A5/B4 high：把中心重启与同实例断线混同；R008 规定中心重启关闭 MCP 会话并须重新选择，而 App 连接断线时原会话可保留绑定。
- A2/A5/B4 high：未绑定 tools/list 应返回三个静态工具，而 list_capabilities 才返回 target_not_selected。
- A1：SC-RESYNC 流图需从用户查看/请求工具及用户可见结果开始。
- B2：补 BF205–207 对现有 CapabilityMirror/SelectorDispatch 与未来中心的能力位置映射。

A3/A4/A6/A7 PASS；B1=4、B2=2、B3=4、B4=2。已覆盖旧工具租约、通知不支持兜底、多会话 epoch 与 R008 尚未交付。执行 evidence：`xlf-subagent:R009:analysis-review:01`，provider=direct，independent_context，subagent_role=xlfoundry-analysis-review，skill_loaded=false；review 只读。
