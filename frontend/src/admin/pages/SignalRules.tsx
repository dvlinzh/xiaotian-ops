// 配置 · 信号规则：观察信号的开停、参数与词表在这里调；写操作限主管。
// 页面同时给一组统计（命中 / 入队 / 误报），误报多的信号就该调阈值或停用。
import { useCallback, useEffect, useState } from "react";

import { api, loadUser } from "../../api";
import type { SignalRule, SignalStat } from "../../types";
import { signalLabel } from "../components/signal-meta";

type ParamKind = "number" | "keywords" | "none";

const PARAM_META: Record<string, { kind: ParamKind; label: string; hint: string; field: string }> = {
  repeat_question: {
    kind: "number",
    label: "重复追问阈值",
    hint: "顾客对同一问题说到第几次就算「重复追问」",
    field: "threshold",
  },
  sample: {
    kind: "number",
    label: "抽样比例（%）",
    hint: "未命中信号时按这个比例抽样入队；0 = 关掉抽样",
    field: "ratio",
  },
  negative_feedback: {
    kind: "keywords",
    label: "不满词表（每行一个）",
    hint: "顾客消息命中任意一个词就算「顾客不满」",
    field: "keywords",
  },
};

const paramKind = (key: string): ParamKind => PARAM_META[key]?.kind ?? "none";

export default function SignalRules() {
  const [rules, setRules] = useState<SignalRule[]>([]);
  const [stats, setStats] = useState<SignalStat[]>([]);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  /** 词表 / 数字的就地编辑草稿：key → 文本 */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const canWrite = loadUser()?.role === "supervisor";

  const load = useCallback(async () => {
    try {
      const [ruleRes, statRes] = await Promise.all([api.getSignalRules(), api.getSignalStats()]);
      setRules(ruleRes.rules);
      setStats(statRes.signals);
      setDrafts((prev) => {
        const next = { ...prev };
        ruleRes.rules.forEach((rule) => {
          if (next[rule.key] === undefined) next[rule.key] = draftTextOf(rule);
        });
        return next;
      });
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "信号规则加载失败");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const reload = async () => {
    await load();
  };

  const toggleRule = async (rule: SignalRule) => {
    setError("");
    setFlash("");
    try {
      await api.updateSignalRule(rule.key, { enabled: !rule.enabled });
      setFlash(`${signalLabel(rule.key)} 已${!rule.enabled ? "启用" : "停用"}。`);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  };

  const saveParams = async (rule: SignalRule) => {
    const kind = paramKind(rule.key);
    const text = (drafts[rule.key] ?? "").trim();
    let params: Record<string, unknown> = {};
    if (kind === "number") {
      const value = Number(text);
      if (!Number.isFinite(value) || value < 0) {
        setError("参数要是非负数字。");
        return;
      }
      params = { [PARAM_META[rule.key].field]: Math.round(value) };
    } else if (kind === "keywords") {
      params = { keywords: text.split("\n").map((line) => line.trim()).filter(Boolean) };
    } else {
      return;
    }
    setError("");
    setFlash("");
    try {
      await api.updateSignalRule(rule.key, { params });
      setFlash(`${signalLabel(rule.key)} 参数已保存。`);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  };

  const backfill = async () => {
    setError("");
    setFlash("");
    try {
      const res = await api.backfillSignals();
      setFlash(`已补算 ${res.processed} 条存量会话的信号。`);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "补算失败");
    }
  };

  const statOf = (key: string): SignalStat | undefined => stats.find((stat) => stat.key === key);

  return (
    <div className="adm-page ops-page sigrules-page">
      <header className="ops-head">
        <h1 className="adm-page-title">信号规则</h1>
        <span className="ops-head__meta">
          观察页按这些规则给会话打信号并自动入队；改完即时生效
          {canWrite ? "" : " · 仅主管可改"}
        </span>
        {canWrite ? (
          <button type="button" className="ops-btn" onClick={() => void backfill()} title="给还没评估过的存量会话补算一次信号">
            补算存量会话
          </button>
        ) : null}
      </header>

      {error ? <p className="ops-error">{error}</p> : null}
      {flash ? <p className="ops-flash is-ok">{flash}</p> : null}

      <section className="ops-rblock">
        <h2 className="ops-rblock__title">规则清单</h2>
        <div className="sigrules__list">
          {rules.map((rule) => {
            const kind = paramKind(rule.key);
            const stat = statOf(rule.key);
            return (
              <div className="sigrule" key={rule.key}>
                <div className="sigrule__head">
                  <span className="sigrule__key">{rule.key}</span>
                  <span className="sigrule__name">{rule.name_zh}</span>
                  <span className="ops-qitem__signals">
                    <span className={`ops-tag${rule.enabled ? " ops-tag--signal" : ""}`}>
                      {rule.enabled ? "启用中" : "已停用"}
                    </span>
                  </span>
                  {canWrite ? (
                    <button
                      type="button"
                      className="ops-btn ops-btn--sm"
                      onClick={() => void toggleRule(rule)}
                    >
                      {rule.enabled ? "停用" : "启用"}
                    </button>
                  ) : null}
                </div>
                {rule.description ? <p className="ops-rubric__desc">{rule.description}</p> : null}
                <p className="sigrule__stats">
                  命中 {stat?.hits ?? 0} · 入队 {stat?.enqueued ?? 0} · 误报 {stat?.false_positives ?? 0}
                </p>

                {kind !== "none" ? (
                  <div className="sigrule__params">
                    <label className="ops-field">
                      <span className="ops-field__label">{PARAM_META[rule.key].label}</span>
                      {kind === "number" ? (
                        <input
                          className="ops-input"
                          inputMode="numeric"
                          value={drafts[rule.key] ?? ""}
                          disabled={!canWrite}
                          onChange={(event) =>
                            setDrafts((prev) => ({ ...prev, [rule.key]: event.target.value }))
                          }
                        />
                      ) : (
                        <textarea
                          className="ops-textarea"
                          rows={4}
                          value={drafts[rule.key] ?? ""}
                          disabled={!canWrite}
                          onChange={(event) =>
                            setDrafts((prev) => ({ ...prev, [rule.key]: event.target.value }))
                          }
                        />
                      )}
                      <span className="ops-field__hint">{PARAM_META[rule.key].hint}</span>
                    </label>
                    {canWrite ? (
                      <button
                        type="button"
                        className="ops-btn ops-btn--primary ops-btn--sm"
                        onClick={() => void saveParams(rule)}
                      >
                        保存参数
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
          {rules.length === 0 && !error ? <p className="ops-empty">规则加载中…</p> : null}
        </div>
      </section>
    </div>
  );
}

/** 规则参数 → 编辑框初值 */
function draftTextOf(rule: SignalRule): string {
  const kind = paramKind(rule.key);
  if (kind === "number") {
    const field = PARAM_META[rule.key].field;
    const value = rule.params?.[field];
    return value === undefined || value === null ? "" : String(value);
  }
  if (kind === "keywords") {
    const keywords = rule.params?.keywords;
    return Array.isArray(keywords) ? keywords.join("\n") : "";
  }
  return "";
}
