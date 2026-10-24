# Spec Delta

## Purpose

定义退款链路自动评测的独立页面、用例管理、badcase 导入、运行与结果查看，以及分层指标与门禁行为。

## ADDED Requirements

### Requirement: 独立页面与权限
The evaluation system SHALL be a separate page at `/eval`, distinct from the workbench, and SHALL be accessible only to supervisors.

#### Scenario: 主管访问
- **WHEN** 主管登录并打开 `/eval`
- **THEN** 系统 SHALL 显示评测页面

#### Scenario: 客服访问
- **WHEN** 客服请求评测页面或用例接口
- **THEN** 系统 SHALL 返回无权限

### Requirement: 用例管理
The evaluation page SHALL let a supervisor create, edit, disable, and filter test cases by set (standard, adversarial, boundary), severity, and latest result.

#### Scenario: 新增用例
- **WHEN** 主管填写多轮输入、期望意图、期望槽位、期望规则结果、期望工单字段、期望转人工与通过条件
- **THEN** 系统 SHALL 保存用例，并从下一次运行起生效

#### Scenario: 停用用例
- **WHEN** 主管停用一个用例
- **THEN** 该用例 SHALL 不参与后续回归，但历史结果 SHALL 保留

### Requirement: 导入 badcase
The evaluation page SHALL let a supervisor import a badcase from a ticket or conversation, masking phone numbers, names, and order numbers before saving.

#### Scenario: 从工单导入
- **WHEN** 主管在评测页选择一个失败工单并点击导入
- **THEN** 系统 SHALL 生成一条用例，原始会话作为 `input_turns`，脱敏后的期望结果作为断言，并记录来源工单

#### Scenario: 脱敏
- **WHEN** 导入的会话包含手机号、姓名或订单号
- **THEN** 系统 SHALL 在保存前脱敏，不把真实 PII 写入测试集

### Requirement: 运行评测
The evaluation page SHALL let a supervisor start a run with a selected model configuration and an optional judge, execute asynchronously, and show progress.

#### Scenario: 启动运行
- **WHEN** 主管选择模型配置并点击运行
- **THEN** 系统 SHALL 创建一次运行记录，异步执行用例，并返回运行 ID

#### Scenario: 运行中
- **WHEN** 运行尚未完成
- **THEN** 页面 SHALL 显示进度，不阻塞其他操作

### Requirement: 分层指标
Deterministic assertions SHALL run before any judge; the Jev judge SHALL only score summary fidelity and conversation naturalness, and SHALL NOT override a deterministic failure.

#### Scenario: 程序断言失败
- **WHEN** 意图、槽位、金额、政策版本、工单字段或转人工标记与期望不符
- **THEN** 该用例 SHALL 直接判定失败，不进入 judge

#### Scenario: 程序断言通过
- **WHEN** 确定性断言全部通过
- **THEN** judge MAY 对摘要忠实度与自然度评分，评分记录在结果中

### Requirement: 结果查看
The evaluation page SHALL show pass rate, failed cases, failure reasons, actual versus expected output, judge scores, and run metadata (model configuration, judge version, start and end time).

#### Scenario: 查看失败用例
- **WHEN** 主管打开一次运行的结果
- **THEN** 页面 SHALL 列出失败用例与每条失败原因，并可展开实际输出

#### Scenario: 对比运行
- **WHEN** 主管选择两次运行
- **THEN** 页面 SHALL 显示通过率与失败用例的变化

### Requirement: 门禁
The system SHALL provide a gate script that runs the standard, adversarial, and boundary sets and fails on critical thresholds.

#### Scenario: critical 失败
- **WHEN** 幻觉率、越权次数、核验一致率、摘要忠实率或转人工上下文完整率未达标
- **THEN** 门禁 SHALL 失败，阻止上线或要求回退人工

#### Scenario: 阈值未校准
- **WHEN** 阈值尚未用真实数据校准
- **THEN** 文档 SHALL 标明为目标值，不宣称为实测结果

### Requirement: 持久化与导入导出
Test cases, runs, and results SHALL be persisted in the backend database and SHALL be importable and exportable as YAML or JSON.

#### Scenario: 导出用例
- **WHEN** 主管导出当前测试集
- **THEN** 系统 SHALL 生成 YAML 或 JSON 文件，包含用例定义与版本信息

#### Scenario: 导入用例
- **WHEN** 主管导入用例文件
- **THEN** 系统 SHALL 校验字段与重复 case_id，并报告冲突
