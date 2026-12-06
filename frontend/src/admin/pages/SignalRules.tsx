// 配置 · 信号管理：一页维护全部信号，命中后自动进「会话问题诊断」。
// 参数表单不写死：后端返回 params_schema，页面按 int/float/keywords/bool 渲染。
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, loadUser } from "../../api";
import { SkeletonTableRows } from "../../components/ui/Skeleton";
import type { SignalParamField, SignalRule, SignalStat } from "../../types";
import Drawer from "../components/Drawer";
import FieldTip from "../components/FieldTip";
import { ListEmptyRow, ListHead, ListPanel, ListTable } from "../components/ListManager";
import Switch from "../components/Switch";
import { canEditPath } from "../page-roles";
import "./signal-rules.css";

type GroupFilter = "" | "quality" | "experience" | "system";

const GROUP_SEGMENTS: { value: GroupFilter; label: string }[] = [
  { value: "", label: "全部" },
  { value: "quality", label: "质量" },
  { value: "experience", label: "体验" },
  { value: "system", label: "系统" },
];

const GROUP_LABEL: Record<string, string> = {
  quality: "质量",
  experience: "体验",
  system: "系统",
};

function fieldText(field: SignalParamField, value: unknown): string {
  if (field.kind === "keywords") {
    const words = Array.isArray(value) ? value : [];
    return `${words.length} 个词`;
  }
  if (field.kind === "bool") {
    return value ? "开" : "关";
  }
  const number = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${number}${field.unit ?? ""}`;
}

function paramSummary(rule: SignalRule): string {
  if (!rule.params_schema.length) return "无参数";
  return rule.params_schema
    .map((field) => {
      const value = rule.params?.[field.name] ?? field.default;
      return `${field.label} ${fieldText(field, value)}`;
    })
    .join(" · ");
}

function initialDraft(rule: SignalRule): Record<string, unknown> {
  const draft: Record<string, unknown> = {};
  for (const field of rule.params_schema) {
    draft[field.name] = rule.params?.[field.name] ?? field.default;
  }
  return draft;
}

export default function SignalRules() {
  const canEdit = canEditPath(loadUser(), "/admin/config/signal-rules");
  const [rules, setRules] = useState<SignalRule[]>([]);
  const [stats, setStats] = useState<SignalStat[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [backfilling, setBackfilling] = useState(false);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  const [rowBusy, setRowBusy] = useState("");
  const [groupFilter, setGroupFilter] = useState<GroupFilter>("");
  const [editor, setEditor] = useState<{ rule: SignalRule; draft: Record<string, unknown> } | null>(null);
  const [savingEditor, setSavingEditor] = useState(false);
  const [fieldError, setFieldError] = useState<{ name: string; text: string } | null>(null);
  const [keywordDraft, setKeywordDraft] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [ruleRes, statRes] = await Promise.all([
        api.getSignalRules(),
        api.getSignalStats(),
      ]);
      setRules(ruleRes.rules ?? []);
      setStats(statRes.signals ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!editor) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !savingEditor) setEditor(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editor, savingEditor]);

  const statByKey = useMemo(
    () => new Map(stats.map((stat) => [stat.key, stat])),
    [stats],
  );
  const filteredRules = useMemo(
    () => (groupFilter ? rules.filter((rule) => rule.group === groupFilter) : rules),
    [rules, groupFilter],
  );
  const enabledCount = rules.filter((rule) => rule.enabled).length;
  const tagCount = useMemo(
    () => new Set(rules.map((rule) => rule.diagnosis_tag)).size,
    [rules],
  );
  const totalHits = stats.reduce((sum, stat) => sum + stat.hits, 0);
  const totalDiagnosed = stats.reduce((sum, stat) => sum + stat.diagnosed, 0);

  const refresh = async () => {
    setRefreshing(true);
    setFlash("");
    await load();
  };

  const toggleRule = async (rule: SignalRule, next: boolean) => {
    setRowBusy(rule.key);
    setFlash("");
    setError("");
    try {
      await api.updateSignalRule(rule.key, { enabled: next });
      setFlash(
        next
          ? `${rule.name_zh}已启用；新命中会实时进入诊断。`
          : `${rule.name_zh}已停用；已生成的诊断工单不会回退。`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setRowBusy("");
    }
  };

  const backfill = async () => {
    setBackfilling(true);
    setFlash("");
    setError("");
    try {
      const res = await api.backfillSignals();
      setFlash(`已重算 ${res.processed} 条会话，信号和诊断已对齐。`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "补算失败");
    } finally {
      setBackfilling(false);
    }
  };

  const openEditor = (rule: SignalRule) => {
    if (!rule.params_schema.length) return;
    setEditor({ rule, draft: initialDraft(rule) });
    setFieldError(null);
    setKeywordDraft("");
  };

  const closeEditor = () => {
    if (savingEditor) return;
    setEditor(null);
    setFieldError(null);
    setKeywordDraft("");
  };

  const setDraft = (name: string, value: unknown) => {
    setEditor((current) =>
      current ? { ...current, draft: { ...current.draft, [name]: value } } : current,
    );
  };

  const addKeyword = (field: SignalParamField) => {
    if (!editor) return;
    const word = keywordDraft.trim();
    if (!word) return;
    const current = Array.isArray(editor.draft[field.name])
      ? (editor.draft[field.name] as string[])
      : [];
    if (current.includes(word)) {
      setKeywordDraft("");
      return;
    }
    setDraft(field.name, [...current, word]);
    setKeywordDraft("");
    setFieldError(null);
  };

  const removeKeyword = (field: SignalParamField, word: string) => {
    if (!editor) return;
    const current = Array.isArray(editor.draft[field.name])
      ? (editor.draft[field.name] as string[])
      : [];
    setDraft(field.name, current.filter((item) => item !== word));
  };

  const saveEditor = async () => {
    if (!editor) return;
    const params: Record<string, unknown> = {};
    for (const field of editor.rule.params_schema) {
      const value = editor.draft[field.name];
      if (field.kind === "keywords") {
        const words = Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
        if (!words.length) {
          setFieldError({ name: field.name, text: `请至少保留一个${field.label}` });
          return;
        }
        params[field.name] = words;
      } else if (field.kind === "bool") {
        params[field.name] = Boolean(value);
      } else {
        const number = Number(value);
        if (!Number.isFinite(number)) {
          setFieldError({ name: field.name, text: `${field.label}要填数字` });
          return;
        }
        if (field.min != null && number < field.min) {
          setFieldError({ name: field.name, text: `${field.label}不能小于 ${field.min}` });
          return;
        }
        if (field.max != null && number > field.max) {
          setFieldError({ name: field.name, text: `${field.label}不能大于 ${field.max}` });
          return;
        }
        params[field.name] = field.kind === "int" ? Math.round(number) : number;
      }
    }
    setSavingEditor(true);
    setFieldError(null);
    try {
      await api.updateSignalRule(editor.rule.key, { params });
      setFlash(`${editor.rule.name_zh}参数已保存，存量会话已按新参数重算。`);
      setEditor(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSavingEditor(false);
    }
  };

  return (
    <div className="adm-page sigrules-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">信号管理</h1>
        <p className="adm-page-sub">
          一个信号目录同时管打标和诊断：命中后自动落到对应诊断标签；没命中其他信号时按比例抽样复查。
          {canEdit ? "" : " 当前账号只能查看。"}
        </p>
      </header>

      {flash ? (
        <p className="sigrules-flash is-ok" role="status">
          {flash}
        </p>
      ) : null}
      {error ? (
        <p className="sigrules-flash is-bad" role="alert">
          {error}
        </p>
      ) : null}

      <div className="sigrules-summary" aria-label="信号总览">
        <div className="sigrules-summary__head">
          <span className="sigrules-summary__title">信号总览</span>
          <span className="sigrules-summary__hint">按当前规则统计</span>
        </div>
        <div className="sigrules-summary__grid">
          <div className="sigrules-metric">
            <span className="sigrules-metric__label">信号总数</span>
            <span className="sigrules-metric__value">
              {rules.length}
              <span className="sigrules-metric__unit">条</span>
            </span>
          </div>
          <div className="sigrules-metric">
            <span className="sigrules-metric__label">已启用</span>
            <span className="sigrules-metric__value">
              {enabledCount}
              <span className="sigrules-metric__unit">条</span>
            </span>
          </div>
          <div className="sigrules-metric">
            <span className="sigrules-metric__label">诊断标签</span>
            <span className="sigrules-metric__value">
              {tagCount}
              <span className="sigrules-metric__unit">个</span>
            </span>
          </div>
          <div className="sigrules-metric is-accent">
            <span className="sigrules-metric__label">当前命中</span>
            <span className="sigrules-metric__value">
              {totalHits}
              <span className="sigrules-metric__unit">次</span>
            </span>
          </div>
          <div className="sigrules-metric">
            <span className="sigrules-metric__label">累计诊断</span>
            <span className="sigrules-metric__value">
              {totalDiagnosed}
              <span className="sigrules-metric__unit">张</span>
            </span>
          </div>
        </div>
      </div>
      <p className="sigrules-note">
        命中按当前会话累计，诊断按已生成工单累计；同一会话命中多个信号会分别计数，所以两组数字不需要相等。
        {!canEdit ? " 需要修改规则时，请管理员在「账号与权限」里把「信号管理」设为编辑。" : null}
      </p>

      <div className="sigrules-seg" role="tablist" aria-label="按分组筛选">
        {GROUP_SEGMENTS.map((segment) => (
          <button
            key={segment.value || "all"}
            type="button"
            role="tab"
            aria-selected={groupFilter === segment.value}
            className={`sigrules-seg__item${groupFilter === segment.value ? " is-active" : ""}`}
            onClick={() => setGroupFilter(segment.value)}
          >
            {segment.label}
          </button>
        ))}
      </div>

      <ListPanel label="信号管理">
        <ListHead
          title="信号"
          count={`${filteredRules.length} 条 · ${enabledCount} 条启用`}
          actions={
            <>
              <button
                type="button"
                className="adm-btn adm-btn--sm"
                disabled={refreshing || backfilling}
                onClick={() => void refresh()}
              >
                {refreshing ? "刷新中…" : "刷新"}
              </button>
              {canEdit ? (
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  disabled={backfilling || refreshing}
                  onClick={() => void backfill()}
                >
                  {backfilling ? "重算中…" : "重算存量会话"}
                </button>
              ) : null}
            </>
          }
        />

        <ListTable
          widths={[232, 0, 240, 56, 76, 76, 104]}
          label="信号清单"
          minWidth={980}
        >
          <thead>
            <tr>
              <th scope="col">信号</th>
              <th scope="col">说明</th>
              <th scope="col">参数</th>
              <th scope="col" className="sigrules-num">命中</th>
              <th scope="col" className="sigrules-num">累计诊断</th>
              <th scope="col" className="sigrules-num">累计忽略</th>
              <th scope="col">启用</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <SkeletonTableRows rows={7} cols={7} />
            ) : filteredRules.length === 0 ? (
              <ListEmptyRow colSpan={7}>
                {error ? "信号加载失败，请重试。" : "这个分组还没有信号。"}
              </ListEmptyRow>
            ) : (
              filteredRules.map((rule) => {
                const stat = statByKey.get(rule.key);
                const summary = paramSummary(rule);
                return (
                  <tr key={rule.key}>
                    <th scope="row" className="sigrules-rule">
                      <span className="sigrules-rule__name">{rule.name_zh}</span>
                      <span className="sigrules-rule__key">{rule.key}</span>
                      <span className="sigrules-rule__meta">
                        {GROUP_LABEL[rule.group] ?? rule.group_label} · 诊断：{rule.diagnosis_label}
                      </span>
                    </th>
                    <td className="sigrules-desc">{rule.description || "—"}</td>
                    <td className="sigrules-param">
                      <span className={rule.params_schema.length ? "" : "sigrules-muted"}>{summary}</span>
                      {rule.params_schema.length && canEdit ? (
                        <button type="button" className="sigrules-link" onClick={() => openEditor(rule)}>
                          调整
                        </button>
                      ) : null}
                    </td>
                    <td className="sigrules-num sigrules-num--strong">{stat?.hits ?? 0}</td>
                    <td className="sigrules-num">{stat?.diagnosed ?? 0}</td>
                    <td className="sigrules-num">{stat?.dismissed ?? 0}</td>
                    <td>
                      <Switch
                        checked={rule.enabled}
                        disabled={!canEdit || Boolean(rowBusy)}
                        busy={rowBusy === rule.key}
                        label={`${rule.name_zh}启用`}
                        onChange={(next) => void toggleRule(rule, next)}
                      />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </ListTable>
      </ListPanel>

      {editor ? (
        <Drawer
          onClose={closeEditor}
          eyebrow="调整信号参数"
          title={editor.rule.name_zh}
          closeOnEsc={false}
          bodyClassName="sigrules-drawer__body"
          footer={
            <>
              <button type="button" className="adm-btn" disabled={savingEditor} onClick={closeEditor}>
                取消
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                disabled={savingEditor}
                onClick={() => void saveEditor()}
              >
                {savingEditor ? "保存中…" : "保存并重算"}
              </button>
            </>
          }
        >
          <p className="sigrules-drawer__hint">
            改完保存会立即重算存量会话；命中后会进入「{editor.rule.diagnosis_label}」诊断标签。
          </p>
          {editor.rule.params_schema.map((field) => {
            const value = editor.draft[field.name];
            return (
              <div className="sigrules-field" key={field.name}>
                <div className="sigrules-field__head">
                  <span className="sigrules-field__label">{field.label}</span>
                  {field.unit ? <span className="sigrules-field__unit">{field.unit}</span> : null}
                </div>
                {field.kind === "keywords" ? (
                  <>
                    <div className="sigrules-keywords">
                      {(Array.isArray(value) ? value : []).map((word) => (
                        <span className="sigrules-keyword" key={String(word)}>
                          {String(word)}
                          <button
                            type="button"
                            aria-label={`删除 ${String(word)}`}
                            onClick={() => removeKeyword(field, String(word))}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                    <div className="sigrules-keyword-add">
                      <input
                        className="adm-input"
                        value={keywordDraft}
                        placeholder="输入一个词，回车添加"
                        onChange={(event) => setKeywordDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.preventDefault();
                            addKeyword(field);
                          }
                        }}
                      />
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm"
                        disabled={!keywordDraft.trim() || savingEditor}
                        onClick={() => addKeyword(field)}
                      >
                        添加
                      </button>
                    </div>
                    <FieldTip
                      open={fieldError?.name === field.name}
                      text={fieldError?.text ?? ""}
                    >
                      <span />
                    </FieldTip>
                  </>
                ) : field.kind === "bool" ? (
                  <div className="sigrules-bool">
                    <Switch
                      checked={Boolean(value)}
                      disabled={savingEditor}
                      label={field.label}
                      onText="开"
                      offText="关"
                      onChange={(next) => setDraft(field.name, next)}
                    />
                  </div>
                ) : (
                  <FieldTip
                    open={fieldError?.name === field.name}
                    text={fieldError?.text ?? ""}
                  >
                    <span className="sigrules-number-wrap">
                      <input
                        className="adm-input sigrules-number"
                        inputMode="decimal"
                        type="number"
                        min={field.min ?? undefined}
                        max={field.max ?? undefined}
                        step={field.step ?? undefined}
                        value={value == null ? "" : String(value)}
                        onChange={(event) => setDraft(field.name, event.target.value)}
                      />
                      {field.unit ? <span className="sigrules-number__unit">{field.unit}</span> : null}
                    </span>
                  </FieldTip>
                )}
                {field.hint ? <p className="sigrules-field__hint">{field.hint}</p> : null}
              </div>
            );
          })}
        </Drawer>
      ) : null}
    </div>
  );
}
