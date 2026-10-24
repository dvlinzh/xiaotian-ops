# Spec Delta

## ADDED Requirements

### Requirement: 评测系统独立运行
The evaluation system SHALL run as a standalone development tool in its own repository with its own backend service and frontend, its own database, and no customer-facing role gate; it SHALL locate the product code through a configurable root path, verify required files at startup, and refuse to start with a clear error when the product code is missing.

#### Scenario: 独立启动
- **WHEN** 开发者启动评测后端与前端
- **THEN** 评测系统 SHALL 在不启动产品后端的情况下运行，产品代码通过配置路径白盒加载

#### Scenario: 产品路径缺失
- **WHEN** 配置的产品代码路径不存在或缺少关键文件
- **THEN** 评测后端 SHALL 打印明确错误并拒绝启动

#### Scenario: 产品库只读
- **WHEN** 评测系统读取产品数据库（如从工单导入 badcase）
- **THEN** 连接 SHALL 为只读，评测系统 SHALL NOT 提供任何写产品库的能力

### Requirement: YAML 测试集唯一来源
The evaluation test cases SHALL live in YAML files under version control as the single source of truth, with an enabled flag per case; the evaluation frontend SHALL view cases read-only, and case add/remove/import SHALL go through file-writing APIs or a CLI with atomic writes.

#### Scenario: 用例启停
- **WHEN** 一条用例的 enabled 为 false
- **THEN** 它 SHALL 保留在文件中但不参与跑批

#### Scenario: 从工单导入 badcase
- **WHEN** 用户通过导入接口提供产品工单标识
- **THEN** 系统 SHALL 以只读方式取工单与会话，按脱敏规则生成用例，原子写入 YAML 并记录来源工单；失败时 SHALL NOT 写入半条用例

#### Scenario: 删除用例
- **WHEN** 用户通过删除接口或 CLI 删除一条用例
- **THEN** YAML 文件 SHALL 更新并保留备份，运行历史不受影响

### Requirement: 白盒跑批与轨迹
The evaluation runner SHALL drive the product conversation function in-process, one isolated in-memory database per case, and SHALL capture a per-turn trace including user input, bot reply, intent, mode, route, blocked flag, ticket reference, rewrite level and reason, screening outcome, and duration, plus the final ticket snapshot and audit events.

#### Scenario: 逐轮轨迹
- **WHEN** 一条多轮用例跑批完成
- **THEN** 每一轮 SHALL 有完整 TurnRecord，改写降级级别逐轮可查

#### Scenario: 单例失败隔离
- **WHEN** 一条用例运行中抛出异常
- **THEN** 该用例 SHALL 标记失败并记录原因，批次其余用例 SHALL 继续

### Requirement: 分层评分与事实口径
The evaluation system SHALL score each case with rule checks, an optional LLM judge (fact-level: supported key facts over total key facts; unsupported assertions over total assertions), and human review for human checkpoints; the judge provider SHALL be the same Jev structured judgment API used by the product, configured only in the evaluation environment.

#### Scenario: 规则检查证据
- **WHEN** 一条规则检查失败
- **THEN** 结果 SHALL 带证据（第几轮、哪个字段、期望与实际）

#### Scenario: judge 关闭或未校准
- **WHEN** judge 未启用、不可用，或对应维度未完成校准
- **THEN** 相关指标 SHALL 标记 unverified，门禁默认失败并记录原因

### Requirement: 裁判校准
The evaluation system SHALL sample judge-scored checkpoints for blind human review, accumulate 50–100 human labels per dimension across batches, and only allow a dimension into the deployment gate when agreement reaches 90 percent; agreement below 80 percent SHALL be flagged red with a prompt-rewrite hint.

#### Scenario: 校准报告
- **WHEN** 人工评审累积足够样本
- **THEN** 校准页 SHALL 按批次与维度展示一致率，低于 80% 标红，80%–90% 标黄

#### Scenario: 样本不足
- **WHEN** 某维度人工标注不足
- **THEN** 该维度 SHALL 保持 unverified 并继续收集

### Requirement: CLI 门禁
The evaluation CLI SHALL run a full batch against the enabled test sets and exit non-zero when any critical failure exists or any metric misses its threshold, including High-tier policy compliance, ticket completeness, and first-response latency; uncalibrated-judge metrics SHALL block by default with explicit override flags, and every override SHALL be recorded on the batch.

#### Scenario: 门禁通过
- **WHEN** 全部指标达到阈值且无 critical 失败
- **THEN** CLI SHALL 退出码 0 并打印批次报告

#### Scenario: 门禁失败
- **WHEN** 任一 critical 失败或指标低于阈值
- **THEN** CLI SHALL 退出码 1 并指明失败项

#### Scenario: 未校准放行
- **WHEN** 用户以显式开关放行未校准 judge 指标
- **THEN** 批次 SHALL 记录该放行及原因

### Requirement: 批次管理与保留
The evaluation system SHALL keep batch traces until manually deleted, expose batch deletion with cascade to results, checkpoints, reviews and traces, and record per-batch metadata including test set version, product model, and judge model/version.

#### Scenario: 手动清理
- **WHEN** 用户删除一个批次
- **THEN** 其结果、检查点、人工评审与轨迹 SHALL 级联删除；其他批次不受影响

#### Scenario: 批次元数据
- **WHEN** 一次跑批完成
- **THEN** 批次 SHALL 记录测试集版本、产品模型、judge 模型与版本、校准状态
