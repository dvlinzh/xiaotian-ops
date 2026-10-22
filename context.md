# 核心术语

> 从 `docs/refund-chain-design.md` 提炼。每个术语给出中文、English 与一句话定义。新增术语先改这里，再改设计文档。

| 中文 | English | 一句话定义 |
|---|---|---|
| 退款申请工单 | Refund Application Ticket | bot 核验后生成的备料单据，写清诉求、订单、产品规则、核验结果、材料与原始上下文，交客服执行。 |
| 规则引擎 | Rules Engine | 按产品政策判定可退性与金额的确定性系统，bot 只读取结果，不自行计算。 |
| 快照一致性校验 | Snapshot Consistency Check | 把 bot 生成的申请与规则引擎返回的订单号、金额、政策版本逐字段比对，不一致就转人工。 |
| 提示词筛查 | Prompt Screening | 在模型处理前拦截注入、敏感与越界请求的输入护栏。 |
| 用户语言重写 | Query Rewriting | 把口语、错别字与省略补成规范查询，再做意图识别。 |
| 意图识别 | Intent Recognition | 判断用户这句话属于退款、改期、查询、投诉还是闲聊。 |
| 权限分级 | Permission Ladder | L0 只读、L1 可逆写、L2 核验与备料、L3 人工专属的四级权限。 |
| 人工接手 | Human Handoff | 把会话、工单、材料与完整上下文交给人工客服的动作。 |
| 情况摘要 | Situation Summary | 对顾客原话、争议点、已核实项与待确认项的简短整理。 |
| 完整上下文窗口 | Full Context Window | 转人工时一并交付的原始对话，人工不用顾客重述。 |
| 材料获取状态 | Evidence Status | 证明材料的状态：已提供、追问一次未提供、疑似编造停止追问。 |
| 工单信息完整率 | Ticket Completeness Rate | 必填字段齐全的工单数 ÷ 工单总数。 |
| 核验一致率 | Verification Match Rate | 三项核验全部一致的工单数 ÷ 工单总数。 |
| 人工重问率 | Human Re-ask Rate | 人工接手后再次询问订单号或已答信息的会话数 ÷ 转人工会话数。 |
| 首响时延 | First Response Latency | 用户消息到 bot 首条有效回复的时间。 |
| 越权次数 | Unauthorized Action Count | bot 执行了本应由人工执行的动作的次数，目标为 0。 |
| 场景×诉求×权限清单 | Scenario × Need × Permission Matrix | 按用户、场景、现状、期望、能力与权限级别整理的需求清单。 |
| 示例对话 · 记忆重建 | Memory-reconstructed Example Dialogue | 按作者记忆重构的示例对话，不是真实客服记录。 |
| 待业务确认 | Pending Business Confirmation | 来自记忆、需要业务方核实的口径或数字。 |
