# ADR-006: v1 移除 ChromaDB 与 RAG

- 状态：已接受
- 日期：2026-10-22
- 相关：`openspec/changes/refund-workbench-v1/design.md`；`backend/app/agent/tools.py`

## 背景

架构里设计了 ChromaDB 做退款政策检索，但代码里的 `search_policy` 从未被调用，`ENABLE_CHROMA` 默认关闭。政策原文已经随 `refund_rules.policy_text` 落到工单上，规则引擎也不参与算钱之外的检索。

## 决策

1. v1 移除 `chromadb` 依赖、`search_policy`、`_sql_policy_search` 与 seed 写入。
2. 政策原文与版本只从 `refund_rules` 表读取，随工单快照保存。
3. 文档删除 ChromaDB / RAG 相关描述；技术栈里不再出现向量库。
4. 升级触发：单个产品的政策文档多到一条结构化规则装不下，或需要跨产品条款问答时，再评估检索方案。

## 备选方案

- **接进 lookup 节点**：能让设计里的检索能力变成真的，但需要额外做写入、召回质量、降级与测试，v1 的时间预算不够。
- **原样保留**：零改动，但留下死代码和解释不清的依赖。

## 后果

- 依赖更少，启动更轻，代码与文档一致。
- 作品集少一个「向量检索」标签；这是有意接受的取舍。
- 如果以后加回检索，应该先定义它解决的具体问题，而不是先选技术。
