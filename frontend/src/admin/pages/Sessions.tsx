// 会话管理：会话生命周期规则的阈值配置 + 执行情况 + 近期自动处理。
// 数据全部来自后端：/api/admin/conversation-rules（阈值与扫描）与 /api/conversations（会话统计）。
// 阈值改动先落在草稿里，失焦即保存；改会批量流转/关闭会话的规则（silent_close / bot_return 等）要二次确认。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, loadUser } from "../../api";
import type {
  ConversationListItem,
  ConversationRule,
  ConversationRuleAction,
  ConversationRulesRunResult,
} from "../../types";
import "./sessions.css";

/** 改这几条规则的阈值（或把它们启用）会批量流转 / 关闭会话，保存前要二次确认。 */
const CONFIRM_KEYS = ["silent_close", "bot_return", "human_return", "customer_done"];

/** 会话列表接口最多返回 200 条，统计口径按这个来。 */
const LIST_LIMIT = 200;

interface Draft {
  minutes: Record<string, number>;
  enabled: Record<string, boolean>;
}

const EMPTY_DRAFT: Draft = { minutes: {}, enabled: {} };

/** 近期处理记录：动作 + 发生时间（后端动作里没有时间戳时用本次扫描时间） */
interface HistoryItem {
  action: ConversationRuleAction;
  at: string;
}

/** 一次待保存的改动 */
interface Change {
  key: string;
  rule?: ConversationRule;
  fromMinutes: number;
  toMinutes: number;
  fromEnabled: boolean;
  toEnabled: boolean;
}

const fmtTime = (iso: string): string => {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

export default function Sessions() {
  // 后端规则接口只开给主管；非主管只读，并禁用阈值输入与开关。
  const canEdit = loadUser()?.role === "supervisor";

  const [rules, setRules] = useState<ConversationRule[]>([]);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [flash, setFlash] = useState<{ text: string; tone: "ok" | "bad" } | null>(null);

  const [list, setList] = useState<ConversationListItem[]>([]);
  const [listError, setListError] = useState("");
  const [runResult, setRunResult] = useState<ConversationRulesRunResult | null>(null);
  const [running, setRunning] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);

  // 点「保存 / 放弃」会先让输入框失焦，blur 里的自动保存要躲开这一下。
  const skipBlur = useRef(false);

  const loadRules = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getConversationRules();
      setRules(res.rules);
      setDraft(EMPTY_DRAFT);
      setLoadError("");
    } catch (err) {
      setRules([]);
      setLoadError(err instanceof Error ? err.message : "规则加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadList = useCallback(async () => {
    try {
      const items = await api.conversations("all");
      setList(items);
      setListError("");
    } catch (err) {
      setListError(err instanceof Error ? err.message : "会话列表加载失败");
    }
  }, []);

  useEffect(() => {
    void loadRules();
    void loadList();
  }, [loadRules, loadList]);

  const ruleByKey = useCallback(
    (key: string) => rules.find((rule) => rule.key === key),
    [rules],
  );

  /** 待保存的改动清单 */
  const changes = useMemo<Change[]>(() => {
    const keys = new Set([...Object.keys(draft.minutes), ...Object.keys(draft.enabled)]);
    return [...keys].map((key) => {
      const rule = ruleByKey(key);
      const fromMinutes = rule?.minutes ?? 0;
      const fromEnabled = rule?.enabled ?? false;
      return {
        key,
        rule,
        fromMinutes,
        toMinutes: draft.minutes[key] ?? fromMinutes,
        fromEnabled,
        toEnabled: draft.enabled[key] ?? fromEnabled,
      };
    });
  }, [draft, ruleByKey]);

  const dirty = changes.length > 0;
  // 批量关会话的规则：改阈值或启用要确认；停用是收手，不用打断。
  const needConfirm = changes.some(
    (change) =>
      CONFIRM_KEYS.includes(change.key) &&
      (change.fromMinutes !== change.toMinutes || (!change.fromEnabled && change.toEnabled)),
  );

  const stageMinutes = (key: string, value: number) => {
    setDraft((prev) => {
      const minutes = { ...prev.minutes };
      const base = ruleByKey(key)?.minutes ?? 0;
      if (value === base) delete minutes[key];
      else minutes[key] = value;
      return { ...prev, minutes };
    });
  };

  const stageEnabled = (key: string, value: boolean) => {
    setDraft((prev) => {
      const enabled = { ...prev.enabled };
      const base = ruleByKey(key)?.enabled ?? false;
      if (value === base) delete enabled[key];
      else enabled[key] = value;
      return { ...prev, enabled };
    });
  };

  const doSave = useCallback(async () => {
    setSaving(true);
    try {
      const res = await api.updateConversationRules({
        minutes: draft.minutes,
        enabled: draft.enabled,
      });
      setRules(res.rules);
      setDraft(EMPTY_DRAFT);
      setConfirmOpen(false);
      setFlash({ text: "阈值已保存，规则立即生效", tone: "ok" });
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "保存失败", tone: "bad" });
    } finally {
      setSaving(false);
    }
  }, [draft]);

  /** 保存入口：涉及批量关会话的规则要先确认 */
  const requestSave = useCallback(() => {
    if (!dirty) return;
    if (needConfirm) {
      setConfirmOpen(true);
      return;
    }
    void doSave();
  }, [dirty, needConfirm, doSave]);

  const discard = () => {
    setDraft(EMPTY_DRAFT);
    setConfirmOpen(false);
    setFlash(null);
  };

  /** 阈值输入框失焦 → 直接保存（改动已在草稿里） */
  const onThresholdBlur = () => {
    if (skipBlur.current) {
      skipBlur.current = false;
      return;
    }
    requestSave();
  };

  const runOnce = async () => {
    setRunning(true);
    setFlash(null);
    try {
      const res = await api.runConversationRules();
      setRunResult(res);
      const at = new Date().toISOString();
      setHistory((prev) => {
        const seen = new Set<string>();
        const merged: HistoryItem[] = [];
        const incoming = res.actions.map((action) => ({ action, at: action.at ?? at }));
        for (const item of [...incoming, ...prev]) {
          const id = `${item.action.session_id}|${item.action.rule}|${item.action.action}|${item.action.note}`;
          if (seen.has(id)) continue;
          seen.add(id);
          merged.push(item);
          if (merged.length >= 50) break;
        }
        return merged;
      });
      setFlash({
        text: `扫描 ${res.scanned} 条会话，处理 ${res.processed} 条`,
        tone: "ok",
      });
      await loadList();
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "执行失败", tone: "bad" });
    } finally {
      setRunning(false);
    }
  };

  /** 当前会话按状态统计（数据来自真实会话列表） */
  const stats = useMemo(() => {
    const open = list.filter((item) => item.handling_mode !== "closed");
    return {
      open: open.length,
      waiting: open.filter((item) => item.handling_mode === "waiting_human").length,
      human: open.filter((item) => item.handling_mode === "human").length,
      silent: open.filter((item) => item.handling_mode === "silent").length,
      autoClosed: list.filter(
        (item) =>
          item.handling_mode === "closed" &&
          (item.close_reason === "customer_silent" || item.close_reason === "customer_done"),
      ).length,
    };
  }, [list]);

  /** 本次扫描按规则的命中次数：后端给的是 R1/R2 这类编号，靠动作里的 key 换中文名 */
  const ruleNameByCode = useMemo(() => {
    const map: Record<string, string> = {};
    (runResult?.actions ?? []).forEach((action) => {
      map[action.rule] = ruleByKey(action.key)?.name ?? action.key;
    });
    return map;
  }, [runResult, ruleByKey]);

  const nameOf = (key: string) => ruleByKey(key)?.name ?? key;

  return (
    <div className="adm-page sessions-page">
      <header className="adm-page-head sessions-head">
        <div className="sessions-head__text">
          <h1 className="adm-page-title">会话管理</h1>
          <p className="adm-page-sub">按规则自动收敛会话，避免堆积</p>
        </div>
        <div className="adm-page-actions">
          {canEdit ? null : <span className="sessions-rolehint">仅主管可修改</span>}
          <button
            type="button"
            className="adm-btn adm-btn--sm"
            disabled={dirty}
            title={dirty ? "有未保存的改动，先保存或放弃" : "重新拉取规则与会话状态"}
            onClick={() => {
              void loadRules();
              void loadList();
            }}
          >
            刷新
          </button>
        </div>
      </header>

      {flash ? <p className={`sessions-flash is-${flash.tone}`}>{flash.text}</p> : null}

      {/* ---------- 规则表 ---------- */}
      <section className="sessions-panel" aria-label="会话生命周期规则">
        <header className="sessions-panel__head">
          <h2>生命周期规则</h2>
          <span className="sessions-panel__hint">
            改完阈值点「保存阈值」或直接失焦保存；关闭静默、回收队列这类规则会批量流转会话，保存前会再确认一次。
          </span>
        </header>

        {canEdit ? null : (
          <p className="sessions-notice">
            当前身份不是主管：阈值输入框与开关已禁用，规则清单仅供查看。
          </p>
        )}

        {dirty ? (
          <div
            className="sessions-dirtybar"
            onMouseDown={() => {
              skipBlur.current = true;
            }}
          >
            <span className="sessions-dirtybar__text">
              有 {changes.length} 处未保存的改动
            </span>
            <button type="button" className="adm-btn adm-btn--sm" onClick={discard}>
              放弃
            </button>
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--primary"
              disabled={saving}
              onClick={requestSave}
            >
              {saving ? "保存中…" : "保存阈值"}
            </button>
          </div>
        ) : null}

        {loading ? (
          <p className="sessions-empty">正在加载规则…</p>
        ) : loadError ? (
          <p className="sessions-empty">
            规则加载失败：{loadError}
            {canEdit ? null : "（该接口只对主管开放）"}
          </p>
        ) : (
          <div className="adm-table-wrap">
            <table className="adm-table sessions-table">
              <colgroup>
                <col style={{ width: 190 }} />
                <col />
                <col style={{ width: 128 }} />
                <col style={{ width: 96 }} />
                <col style={{ width: 76 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">规则</th>
                  <th scope="col">说明</th>
                  <th scope="col">阈值</th>
                  <th scope="col">启用</th>
                  <th scope="col">操作</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((rule) => {
                  const minutes = draft.minutes[rule.key] ?? rule.minutes;
                  const enabled = draft.enabled[rule.key] ?? rule.enabled;
                  const rowDirty =
                    rule.key in draft.minutes || rule.key in draft.enabled;
                  return (
                    <tr key={rule.key} className={rowDirty ? "is-dirty" : undefined}>
                      <th scope="row" className="sessions-rule">
                        <span className="sessions-rule__name">{rule.name}</span>
                        <span className="sessions-rule__key">{rule.key}</span>
                      </th>
                      <td className="sessions-desc">
                        {rule.description || "命中后按规则自动处理这条会话。"}
                      </td>
                      <td>
                        {rule.editable ? (
                          <div className="sessions-threshold">
                            <input
                              className="adm-input sessions-number"
                              type="number"
                              min={1}
                              step={1}
                              value={minutes}
                              disabled={!canEdit}
                              aria-label={`${rule.name} 阈值（分钟）`}
                              onChange={(event) => {
                                const value = Number(event.target.value);
                                if (Number.isFinite(value) && value >= 1) {
                                  stageMinutes(rule.key, Math.round(value));
                                }
                              }}
                              onBlur={onThresholdBlur}
                            />
                            <span className="sessions-unit">分钟</span>
                          </div>
                        ) : (
                          <span className="sessions-immediate">立即触发</span>
                        )}
                      </td>
                      <td>
                        <label className="sessions-switch">
                          <input
                            type="checkbox"
                            checked={enabled}
                            disabled={!canEdit}
                            aria-label={`${rule.name} 启用`}
                            onChange={(event) => stageEnabled(rule.key, event.target.checked)}
                          />
                          <span className="sessions-switch__track" aria-hidden="true">
                            <span className="sessions-switch__thumb" />
                          </span>
                          <span className="sessions-switch__text">
                            {enabled ? "启用" : "停用"}
                          </span>
                        </label>
                      </td>
                      <td>
                        {rule.editable && minutes !== rule.default_minutes ? (
                          <button
                            type="button"
                            className="sessions-link"
                            disabled={!canEdit}
                            // 避免这一下让输入框失焦、把半改的值自动存了
                            onMouseDown={(event) => event.preventDefault()}
                            onClick={() => stageMinutes(rule.key, rule.default_minutes)}
                          >
                            恢复默认
                          </button>
                        ) : (
                          <span className="sessions-default">默认 {rule.default_minutes} 分钟</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 执行情况 ---------- */}
      <section className="sessions-panel" aria-label="执行情况">
        <header className="sessions-panel__head">
          <h2>执行情况</h2>
          <span className="sessions-panel__hint">
            统计口径：{canEdit ? `最近 ${LIST_LIMIT} 条会话` : "我的会话"}（按最后一条消息排序）
          </span>
          <div className="sessions-panel__actions">
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--primary"
              disabled={running || !canEdit}
              title={canEdit ? "按当前阈值扫一遍全部未关闭会话" : "仅主管可执行"}
              onClick={() => void runOnce()}
            >
              {running ? "执行中…" : "立即执行一次"}
            </button>
          </div>
        </header>

        <div className="sessions-stats">
          {(
            [
              { key: "open", label: "当前未关闭", value: stats.open },
              { key: "waiting", label: "待接管", value: stats.waiting },
              { key: "human", label: "人工接待中", value: stats.human },
              { key: "silent", label: "静默", value: stats.silent },
              { key: "autoClosed", label: "已自动关闭", value: stats.autoClosed },
            ] as const
          ).map((item) => (
            <div className="sessions-stat" key={item.key}>
              <span className="sessions-stat__label">{item.label}</span>
              <span className="sessions-stat__val">{item.value}</span>
            </div>
          ))}
        </div>

        {listError ? <p className="sessions-empty">会话列表加载失败：{listError}</p> : null}

        {runResult ? (
          <p className="sessions-runline">
            本次扫描 {runResult.scanned} 条会话，处理 {runResult.processed} 条
            {Object.keys(runResult.by_rule).length
              ? ` · 按规则：${Object.entries(runResult.by_rule)
                  .map(([code, count]) => `${ruleNameByCode[code] ?? code} ${count} 条`)
                  .join(" / ")}`
              : " · 没有命中任何规则"}
          </p>
        ) : null}
      </section>

      {/* ---------- 近期自动处理 ---------- */}
      <section className="sessions-panel" aria-label="近期自动处理">
        <header className="sessions-panel__head">
          <h2>近期自动处理</h2>
          <span className="sessions-panel__hint">
            后端只返回最近一次扫描的结果，这里汇总本页触发过的扫描记录。
          </span>
        </header>
        {history.length === 0 ? (
          <p className="sessions-empty">
            还没有处理记录。点「立即执行一次」跑一次扫描，这里会列出命中的会话。
          </p>
        ) : (
          <div className="adm-table-wrap">
            <table className="adm-table sessions-table">
              <colgroup>
                <col style={{ width: 140 }} />
                <col style={{ width: 190 }} />
                <col />
                <col style={{ width: 180 }} />
                <col style={{ width: 132 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col">会话号</th>
                  <th scope="col">命中规则</th>
                  <th scope="col">做了什么</th>
                  <th scope="col">状态变化</th>
                  <th scope="col">时间</th>
                </tr>
              </thead>
              <tbody>
                {history.map((item) => (
                  <tr key={`${item.action.session_id}-${item.action.rule}-${item.action.note}`}>
                    <td className="sessions-no">
                      {item.action.conversation_no || item.action.session_id}
                    </td>
                    <td>
                      {nameOf(item.action.key)}
                      <span className="sessions-code">{item.action.rule}</span>
                    </td>
                    <td className="sessions-note">{item.action.note}</td>
                    <td className="sessions-flow">
                      {item.action.before || "—"} → {item.action.after || "—"}
                    </td>
                    <td className="sessions-time">{fmtTime(item.at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 二次确认 ---------- */}
      {confirmOpen ? (
        <div className="sessions-modal" role="dialog" aria-modal="true" aria-label="确认修改规则阈值">
          <div className="sessions-modal__card">
            <header className="sessions-modal__head">
              <h3>确认修改规则阈值</h3>
              <button
                type="button"
                className="sessions-iconbtn"
                onClick={() => setConfirmOpen(false)}
                aria-label="关闭"
              >
                ×
              </button>
            </header>
            <div className="sessions-modal__body">
              <p className="sessions-modal__warn">
                下面的改动会让系统按新阈值批量流转或关闭会话，保存后立即生效。
              </p>
              <ul className="sessions-modal__list">
                {changes.map((change) => (
                  <li key={change.key}>
                    <b>{change.rule?.name ?? change.key}</b>
                    <span className="sessions-modal__key">{change.key}</span>
                    {change.fromMinutes !== change.toMinutes ? (
                      <span>
                        {change.fromMinutes} 分钟 → {change.toMinutes} 分钟
                      </span>
                    ) : null}
                    {change.fromEnabled !== change.toEnabled ? (
                      <span>
                        {change.fromEnabled ? "启用" : "停用"} → {change.toEnabled ? "启用" : "停用"}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
            <footer className="sessions-modal__foot">
              <button type="button" className="adm-btn adm-btn--sm" onClick={discard}>
                放弃改动
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--primary"
                disabled={saving}
                onClick={() => void doSave()}
              >
                {saving ? "保存中…" : "确认保存"}
              </button>
            </footer>
          </div>
        </div>
      ) : null}
    </div>
  );
}
