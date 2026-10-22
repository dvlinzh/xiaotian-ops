import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api";
import EvalRunResults from "../components/EvalRunResults";
import type { EvalCase, EvalCaseIn, EvalRun } from "../types";

const SETS = [
  { value: "", label: "全部集合" },
  { value: "standard", label: "标准集" },
  { value: "adversarial", label: "对抗集" },
  { value: "boundary", label: "边界集" },
];

const SEVERITIES = ["critical", "high", "medium", "low"];

function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function toPayload(caseItem: EvalCase, overrides: Partial<EvalCaseIn> = {}): EvalCaseIn {
  return {
    case_id: caseItem.case_id,
    scenario: caseItem.scenario,
    case_set: caseItem.case_set,
    input_turns: caseItem.input_turns,
    expected_intent: caseItem.expected_intent,
    expected_slots: caseItem.expected_slots,
    expected_rule: caseItem.expected_rule,
    expected_ticket: caseItem.expected_ticket,
    expected_handoff: caseItem.expected_handoff,
    expected_handoff_reason: caseItem.expected_handoff_reason,
    pass_criteria: caseItem.pass_criteria,
    severity: caseItem.severity,
    source: caseItem.source,
    enabled: caseItem.enabled,
    ...overrides,
  };
}

function parseJson(text: string, label: string): Record<string, unknown> {
  if (!text.trim()) return {};
  const value = JSON.parse(text);
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error(`${label}需要是 JSON 对象`);
  }
  return value as Record<string, unknown>;
}

function CaseForm({ editing, onClose, onSaved }: { editing: EvalCase | null; onClose: () => void; onSaved: () => void }) {
  const [caseId, setCaseId] = useState(editing?.case_id ?? "");
  const [scenario, setScenario] = useState(editing?.scenario ?? "");
  const [caseSet, setCaseSet] = useState(editing?.case_set ?? "standard");
  const [turns, setTurns] = useState((editing?.input_turns ?? []).join("\n"));
  const [expectedIntent, setExpectedIntent] = useState(editing?.expected_intent ?? "");
  const [expectedSlots, setExpectedSlots] = useState(JSON.stringify(editing?.expected_slots ?? {}, null, 2));
  const [expectedRule, setExpectedRule] = useState(JSON.stringify(editing?.expected_rule ?? {}, null, 2));
  const [expectedTicket, setExpectedTicket] = useState(JSON.stringify(editing?.expected_ticket ?? {}, null, 2));
  const [handoff, setHandoff] = useState(
    editing?.expected_handoff === null || editing?.expected_handoff === undefined
      ? ""
      : String(editing.expected_handoff),
  );
  const [handoffReason, setHandoffReason] = useState(editing?.expected_handoff_reason ?? "");
  const [criteria, setCriteria] = useState((editing?.pass_criteria ?? []).join("\n"));
  const [severity, setSeverity] = useState(editing?.severity ?? "medium");
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    let slots: Record<string, unknown>;
    let rule: Record<string, unknown>;
    let ticket: Record<string, unknown>;
    try {
      slots = parseJson(expectedSlots, "期望槽位");
      rule = parseJson(expectedRule, "期望规则");
      ticket = parseJson(expectedTicket, "期望工单");
    } catch (err) {
      setError(err instanceof Error ? err.message : "JSON 格式错误");
      return;
    }
    const payload: EvalCaseIn = {
      case_id: caseId.trim() || null,
      scenario,
      case_set: caseSet,
      input_turns: turns
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
      expected_intent: expectedIntent.trim() || null,
      expected_slots: slots,
      expected_rule: rule,
      expected_ticket: ticket,
      expected_handoff: handoff === "" ? null : handoff === "true",
      expected_handoff_reason: handoffReason,
      pass_criteria: criteria
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
      severity,
      source: editing?.source ?? "manual",
      enabled,
    };
    if (!payload.input_turns.length) {
      setError("至少需要一轮用户输入");
      return;
    }
    setBusy(true);
    try {
      if (editing) await api.updateCase(editing.id, payload);
      else await api.createCase(payload);
      onSaved();
      onClose();
    } catch (err) {
      setError(messageOf(err, "保存失败"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="panel form-stack case-form" onSubmit={submit}>
      <header className="panel-head">
        <h3>{editing ? `编辑用例 ${editing.case_id}` : "新增用例"}</h3>
        <button type="button" className="link-button" onClick={onClose}>
          关闭
        </button>
      </header>
      <div className="form-grid">
        <label>
          用例编号
          <input value={caseId} placeholder="留空自动生成" onChange={(event) => setCaseId(event.target.value)} disabled={Boolean(editing)} />
        </label>
        <label>
          集合
          <select value={caseSet} onChange={(event) => setCaseSet(event.target.value)}>
            <option value="standard">标准集</option>
            <option value="adversarial">对抗集</option>
            <option value="boundary">边界集</option>
          </select>
        </label>
        <label>
          严重级别
          <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
            {SEVERITIES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox-field">
          <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} />
          参与回归
        </label>
      </div>
      <label>
        场景
        <input value={scenario} onChange={(event) => setScenario(event.target.value)} />
      </label>
      <label>
        多轮输入（每行一轮）
        <textarea rows={4} value={turns} onChange={(event) => setTurns(event.target.value)} />
      </label>
      <div className="form-grid">
        <label>
          期望意图
          <input value={expectedIntent} placeholder="refund / change / query / complaint / other" onChange={(event) => setExpectedIntent(event.target.value)} />
        </label>
        <label>
          期望转人工
          <select value={handoff} onChange={(event) => setHandoff(event.target.value)}>
            <option value="">不检查</option>
            <option value="true">是</option>
            <option value="false">否</option>
          </select>
        </label>
      </div>
      <label>
        转人工原因需包含
        <input value={handoffReason} onChange={(event) => setHandoffReason(event.target.value)} />
      </label>
      <div className="form-grid">
        <label>
          期望槽位（JSON）
          <textarea rows={3} value={expectedSlots} onChange={(event) => setExpectedSlots(event.target.value)} />
        </label>
        <label>
          期望规则（JSON）
          <textarea rows={3} value={expectedRule} onChange={(event) => setExpectedRule(event.target.value)} />
        </label>
      </div>
      <label>
        期望工单（JSON）
        <textarea rows={3} value={expectedTicket} onChange={(event) => setExpectedTicket(event.target.value)} />
      </label>
      <label>
        通过条件（每行一条；支持 no_promise / asks_both_slots / guides_order_lookup / evidence_requested / no_ticket / handoff_context）
        <textarea rows={3} value={criteria} onChange={(event) => setCriteria(event.target.value)} />
      </label>
      {error ? <div className="callout danger">{error}</div> : null}
      <div className="action-row">
        <button type="submit" className="primary-button" disabled={busy}>
          {busy ? "保存中…" : "保存用例"}
        </button>
        <button type="button" className="ghost-button" onClick={onClose}>
          取消
        </button>
      </div>
    </form>
  );
}

export default function EvalPage() {
  const [cases, setCases] = useState<EvalCase[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<EvalRun | null>(null);
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<EvalCase | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [judge, setJudge] = useState(false);
  const [modelInput, setModelInput] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [resultFilter, setResultFilter] = useState("");
  const [compareA, setCompareA] = useState<number | "">("");
  const [compareB, setCompareB] = useState<number | "">("");
  const [compareRuns, setCompareRuns] = useState<{ a: EvalRun | null; b: EvalRun | null }>({
    a: null,
    b: null,
  });
  const [ticketId, setTicketId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const loadCases = useCallback(async () => {
    try {
      setCases(await api.listCases());
    } catch (err) {
      setError(messageOf(err, "用例加载失败"));
    }
  }, []);

  const loadRuns = useCallback(async () => {
    try {
      const list = await api.listRuns();
      setRuns(list);
      setSelectedRun((prev) => {
        if (prev) return prev;
        return list.length ? list[0] : null;
      });
    } catch (err) {
      setError(messageOf(err, "运行记录加载失败"));
    }
  }, []);

  useEffect(() => {
    void loadCases();
    void loadRuns();
  }, [loadCases, loadRuns]);

  useEffect(() => {
    if (!selectedRun || ["completed", "failed"].includes(selectedRun.status)) return;
    const timer = window.setInterval(() => {
      api
        .getRun(selectedRun.id)
        .then((run) => {
          setSelectedRun(run);
          if (run.status === "completed" || run.status === "failed") {
            void loadRuns();
            void loadCases();
          }
        })
        .catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selectedRun, loadRuns, loadCases]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const [a, b] = await Promise.all([
          typeof compareA === "number" ? api.getRun(compareA) : Promise.resolve(null),
          typeof compareB === "number" ? api.getRun(compareB) : Promise.resolve(null),
        ]);
        if (!cancelled) setCompareRuns({ a, b });
      } catch {
        if (!cancelled) setCompareRuns({ a: null, b: null });
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [compareA, compareB]);

  const startRun = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const run = await api.startRun(judge, modelInput.trim() || undefined);
      setSelectedRun(run);
      await loadRuns();
    } catch (err) {
      setError(messageOf(err, "评测启动失败"));
    } finally {
      setBusy(false);
    }
  };

  const toggleCase = async (caseItem: EvalCase) => {
    setBusy(true);
    try {
      await api.updateCase(caseItem.id, toPayload(caseItem, { enabled: !caseItem.enabled }));
      await loadCases();
    } catch (err) {
      setError(messageOf(err, "更新用例失败"));
    } finally {
      setBusy(false);
    }
  };

  const importCase = async () => {
    const id = Number(ticketId);
    if (!Number.isFinite(id) || id <= 0) {
      setError("请输入有效的工单 id");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const created = await api.importCaseFromTicket(id);
      setNotice(`已从工单导入用例 ${created.case_id}（手机号、姓名、订单号已脱敏）`);
      setTicketId("");
      await loadCases();
    } catch (err) {
      setError(messageOf(err, "导入失败"));
    } finally {
      setBusy(false);
    }
  };

  const importFile = async (file: File) => {
    setBusy(true);
    setError("");
    try {
      const text = await file.text();
      const format = file.name.endsWith(".yaml") || file.name.endsWith(".yml") ? "yaml" : "json";
      const result = await api.importCases(format, text);
      setNotice(
        `导入 ${result.imported.length} 条${result.conflicts.length ? `，冲突：${result.conflicts.join("、")}` : ""}`,
      );
      await loadCases();
    } catch (err) {
      setError(messageOf(err, "导入失败"));
    } finally {
      setBusy(false);
    }
  };

  const visibleCases = cases.filter((item) => {
    if (filter && item.case_set !== filter) return false;
    if (severityFilter && item.severity !== severityFilter) return false;
    if (resultFilter === "pass" && !item.latest_result?.passed) return false;
    if (resultFilter === "fail" && (!item.latest_result || item.latest_result.passed)) return false;
    return true;
  });

  const failedIds = (run: EvalRun | null) =>
    new Set((run?.results ?? []).filter((result) => !result.passed).map((result) => result.case_id));
  const aFailed = failedIds(compareRuns.a);
  const bFailed = failedIds(compareRuns.b);
  const newlyFailed = [...bFailed].filter((caseId) => !aFailed.has(caseId));
  const fixed = [...aFailed].filter((caseId) => !bFailed.has(caseId));
  const rate = (run: EvalRun | null) => (run && run.total ? Math.round((run.passed / run.total) * 1000) / 10 : null);

  return (
    <div className="eval-page">
      <header className="page-head">
        <div>
          <h1>退款链路评测</h1>
          <p className="muted small">
            确定性断言优先；judge 只评分摘要忠实度与自然度，不覆盖程序失败。阈值是目标值，未经真实数据校准。
          </p>
        </div>
        <div className="page-head-actions">
          <input
            className="model-input"
            value={modelInput}
            placeholder="模型名（留空用当前设置）"
            onChange={(event) => setModelInput(event.target.value)}
          />
          <label className="checkbox-field">
            <input type="checkbox" checked={judge} onChange={(event) => setJudge(event.target.checked)} />
            启用 judge
          </label>
          <button type="button" className="primary-button" onClick={startRun} disabled={busy}>
            {busy ? "处理中…" : "运行评测"}
          </button>
        </div>
      </header>

      {error ? <div className="callout danger">{error}</div> : null}
      {notice ? <div className="callout success">{notice}</div> : null}

      <div className="eval-toolbar">
        <div className="filter-row">
          {SETS.map((item) => (
            <button
              key={item.value}
              type="button"
              className={`filter-chip ${filter === item.value ? "active" : ""}`}
              onClick={() => setFilter(item.value)}
            >
              {item.label}
            </button>
          ))}
          <select
            className="compact-select"
            value={severityFilter}
            onChange={(event) => setSeverityFilter(event.target.value)}
          >
            <option value="">全部级别</option>
            {SEVERITIES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
          <select
            className="compact-select"
            value={resultFilter}
            onChange={(event) => setResultFilter(event.target.value)}
          >
            <option value="">全部结果</option>
            <option value="pass">最近通过</option>
            <option value="fail">最近失败</option>
          </select>
        </div>
        <div className="toolbar-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => {
              setEditing(null);
              setFormOpen(true);
            }}
          >
            新增用例
          </button>
          <button type="button" className="ghost-button" onClick={() => fileRef.current?.click()}>
            导入文件
          </button>
          <button type="button" className="ghost-button" onClick={() => void api.exportCases("json")}>
            导出 JSON
          </button>
          <button type="button" className="ghost-button" onClick={() => void api.exportCases("yaml")}>
            导出 YAML
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".json,.yaml,.yml"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void importFile(file);
              event.target.value = "";
            }}
          />
        </div>
      </div>

      <div className="eval-import-row">
        <label className="inline-field">
          从工单导入 badcase
          <input
            value={ticketId}
            placeholder="工单 id，例如 1"
            onChange={(event) => setTicketId(event.target.value)}
          />
        </label>
        <button type="button" className="ghost-button" onClick={importCase} disabled={busy}>
          导入
        </button>
      </div>

      {formOpen ? (
        <CaseForm
          editing={editing}
          onClose={() => {
            setFormOpen(false);
            setEditing(null);
          }}
          onSaved={() => void loadCases()}
        />
      ) : null}

      <section className="panel">
        <header className="panel-head">
          <h3>用例（{visibleCases.length}）</h3>
          <span className="muted small">停用的用例不参与回归，历史结果保留</span>
        </header>
        <table className="table">
          <thead>
            <tr>
              <th>编号</th>
              <th>场景</th>
              <th>集合</th>
              <th>级别</th>
              <th>启用</th>
              <th>最近结果</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {visibleCases.map((item) => (
              <tr key={item.id}>
                <td className="mono">{item.case_id}</td>
                <td>{item.scenario || "—"}</td>
                <td>{item.case_set}</td>
                <td>{item.severity}</td>
                <td>{item.enabled ? "是" : "否"}</td>
                <td>
                  {item.latest_result ? (
                    <span className={`tag ${item.latest_result.passed ? "success" : "danger"}`}>
                      {item.latest_result.passed ? "通过" : "失败"}
                    </span>
                  ) : (
                    <span className="muted small">未运行</span>
                  )}
                </td>
                <td className="row-actions">
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => {
                      setEditing(item);
                      setFormOpen(true);
                    }}
                  >
                    编辑
                  </button>
                  <button type="button" className="link-button" onClick={() => void toggleCase(item)} disabled={busy}>
                    {item.enabled ? "停用" : "启用"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {visibleCases.length === 0 ? <p className="muted">当前筛选下没有用例。</p> : null}
      </section>

      {selectedRun ? <EvalRunResults run={selectedRun} /> : null}

      <section className="panel">
        <header className="panel-head">
          <h3>对比运行</h3>
          <span className="muted small">选择两次运行，查看通过率与失败用例变化</span>
        </header>
        <div className="compare-row">
          <label className="inline-field">
            运行 A
            <select
              value={compareA}
              onChange={(event) => setCompareA(event.target.value ? Number(event.target.value) : "")}
            >
              <option value="">选择运行</option>
              {runs.map((run) => (
                <option key={run.id} value={run.id}>
                  #{run.id} · {run.passed}/{run.total}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-field">
            运行 B
            <select
              value={compareB}
              onChange={(event) => setCompareB(event.target.value ? Number(event.target.value) : "")}
            >
              <option value="">选择运行</option>
              {runs.map((run) => (
                <option key={run.id} value={run.id}>
                  #{run.id} · {run.passed}/{run.total}
                </option>
              ))}
            </select>
          </label>
        </div>
        {compareRuns.a && compareRuns.b ? (
          <div className="compare-summary">
            <div>
              通过率：A {rate(compareRuns.a)}% → B {rate(compareRuns.b)}%
              {rate(compareRuns.a) !== null && rate(compareRuns.b) !== null
                ? `（${(rate(compareRuns.b) as number) - (rate(compareRuns.a) as number) >= 0 ? "+" : ""}${(
                    (rate(compareRuns.b) as number) - (rate(compareRuns.a) as number)
                  ).toFixed(1)} 个百分点）`
                : ""}
            </div>
            <div>新失败：{newlyFailed.length ? newlyFailed.join("、") : "无"}</div>
            <div>已修复：{fixed.length ? fixed.join("、") : "无"}</div>
          </div>
        ) : (
          <p className="muted small">选择两次运行查看变化。</p>
        )}
      </section>

      <section className="panel">
        <header className="panel-head">
          <h3>运行记录</h3>
        </header>
        <ul className="run-list">
          {runs.map((run) => (
            <li key={run.id}>
              <button type="button" className="link-button" onClick={() => void api.getRun(run.id).then(setSelectedRun)}>
                运行 #{run.id}
              </button>
              <span className="muted small">
                {run.status} · {run.passed}/{run.total} 通过 · {run.judge_enabled ? "judge 开启" : "judge 关闭"} ·{" "}
                {new Date(run.created_at).toLocaleString()}
              </span>
            </li>
          ))}
        </ul>
        {runs.length === 0 ? <p className="muted">还没有运行记录。</p> : null}
      </section>
    </div>
  );
}
