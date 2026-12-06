# 制度检索（RAG）

> 状态：v1（2026-12-02）。入口：运营工作空间 → 开发者后台（`/admin/developer`）。

## 1. 链路

```
已发布制度
  → 切块（层级 / 固定长度）
  → rag_chunks（正文 + 章节路径 + 元数据 + 语义向量）
  → 检索：BM25 关键词 + 大模型语义扩展
  → 融合重排 + 供应商/品类/通用优先级
  → search_knowledge → 回答 + trace.citations
```

## 2. 数据表

| 表 | 用途 |
|---|---|
| `rag_chunks` | 线上切片，`doc_version` 必须等于制度当前版本才可检索 |
| `rag_chunk_previews` | 试跑切片结果，不替换线上索引 |
| `rag_jobs` | 试跑/重建任务：状态、阶段、进度、耗时、失败原因、参数快照 |
| `rag_settings` | 单行设置：切片方式与参数、Top K、语义通道 |

## 3. 切块

- **层级切分**：按标题建 section path；超过最大长度按段落拆；过短的父子相邻段合并。参数：最大长度、最小长度、切到几级标题。
- **固定长度切分**：段落/表格/图片块打包到每段长度；块间保留两端重复。参数：每段长度、两端重复长度。
- **其他切片规则**：自然语言输入，目前解析「表格/图片是否允许切分」；不识别的说法不假装生效。

## 4. 检索

- 关键词：BM25，中文 2 字片段 + 单字意图词（退/改/住/演等）。
- 语义：全局配置的大模型把问题扩写成同义词/业务词，再召回；失败降级本地同义词并标注。可切「本地同义词」通道做对比。
- 融合：两通道分数按最大值归一，关键词 0.55 / 语义 0.45；低于最高分 65% 丢弃。
- 优先级：供应商细则最相关 2 段优先占位；没有供应商则品类规则 2 段；其余按融合得分补齐。

## 5. 更新与快照

- 发布/改版/下架/删除制度：`services/knowledge_admin.py` 立即重建或清理切片；检索还会校验 `doc_version`，旧切片不会被新问题命中。
- 保存切片设置：全量重建已发布制度。
- 回答 trace 的 `lookup_result.citations` 是回答当时的制度编号/标题/版本/片段路径快照，后续改版不回写。

## 6. 页面

### 检索调试

- 输入顾客问题；可调关键词候选数、语义候选数、最终 Top K、语义通道（大模型/本地）。
- 结果展示：来源制度、版本、章节路径、片段正文、关键词/语义/融合得分与排名、命中层级、本次语义扩展词。
- 「保存为默认」影响线上 Agent；只改页面数值则仅本次测试生效。

### 切片管理

- 选已发布制度；配置切片方式与参数；其他切片规则写人话。
- 三个动作：试跑切片（不落线上）、保存设置并重建索引（全量）、重新建立索引（当前制度）。
- 右侧：任务进度/阶段日志/失败原因；切分段数、平均/最短/最长长度；每段章节路径、类型、长度、元数据、正文；可展开对照制度原文。

## 7. 代码位置

- 后端：`backend/app/rag/`（`chunking.py`、`index.py`、`retrieval.py`、`llm_semantic.py`、`settings.py`）、`backend/app/api/rag_admin.py`
- Agent：`backend/app/agent/knowledge.py`（`DbKnowledgeSource`）、`toolbox.py`（`search_knowledge`）、`core/nodes.py`（act 引用汇总）、`agent/graph.py`（trace 写入）
- 前端：`frontend/src/admin/pages/DeveloperConsole.tsx`、`RetrievalDebugPanel.tsx`、`ChunkManagerPanel.tsx`、`developer-console.css`
- 测试：`backend/tests/test_rag.py`
