// Skill 管理：技能（文件夹卡）与工具（小卡）合成一页，挂在开发者后台。
// 技能管流程提示词，工具管说明与启停；两者都进发布快照，回滚一起还原。
import { useCallback, useEffect, useState } from "react";

import { api } from "../../api";
import { SkeletonCards } from "../../components/ui/Skeleton";
import type { ResourceBundle, ResourceSkill, ResourceTool } from "../../types";
import Drawer from "../components/Drawer";
import "./developer-console.css";
import "./resources.css";

const ACCESS_LABEL: Record<string, string> = {
  read: "只读",
  write: "写入",
};

function fmtTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export default function SkillManager() {
  const [data, setData] = useState<ResourceBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [activeKey, setActiveKey] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setData(await api.getAdminResources());
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const skills = data?.skills ?? [];
  const tools = data?.tools ?? [];
  const state = data?.state ?? null;
  const activeSkill = skills.find((item) => item.id === activeKey) ?? null;
  const activeTool = tools.find((item) => item.name === activeKey) ?? null;
  const labels = new Map(tools.map((item) => [item.name, item.label]));

  return (
    <div className="res-page">
      {state ? (
        <div className="res-status">
          <span className="res-status__item">
            think 提示词 <strong>{state.active_version}</strong>
            <span className="res-status__dim">
              骨架 {state.head_chars} + 尾部 {state.tail_chars} 字符，分册按技能拼装
            </span>
          </span>
          {state.overridden ? (
            <span className="res-status__warn">整段被后台覆盖，分册暂不参与拼装</span>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p className="res-error">
          {error}
          <button type="button" className="adm-btn adm-btn--ghost" onClick={() => void load()}>
            重试
          </button>
        </p>
      ) : null}

      {loading ? <SkeletonCards count={8} label="正在加载 Skill 与工具" /> : null}

      {!loading && !error ? (
        <>
          <section className="res-block">
            <div className="res-block__head">
              <h2>技能</h2>
              <span>{skills.length} 个 · 每个是一册流程提示词，改完要发布才生效</span>
            </div>
            <div className="res-grid">
              {skills.map((skill) => (
                <button
                  key={skill.id}
                  type="button"
                  className={`res-card${skill.has_draft ? " res-card--dirty" : ""}`}
                  onClick={() => setActiveKey(skill.id)}
                >
                  <span className="res-card__top">
                    <span className="res-card__name">{skill.name}</span>
                    {skill.has_draft ? <span className="res-card__badge">未发布</span> : null}
                  </span>
                  <span className="res-card__desc">{skill.goal}</span>
                  <span className="res-card__meta">
                    v{skill.version} · 分册 {skill.prompt_chars} 字 · {skill.tools.length} 个工具
                  </span>
                  <span className="res-card__foot">
                    {skill.tools.slice(0, 4).map((name) => (
                      <span key={name} className="res-chip">
                        {labels.get(name) ?? name}
                      </span>
                    ))}
                    {skill.tools.length > 4 ? (
                      <span className="res-chip res-chip--more">+{skill.tools.length - 4}</span>
                    ) : null}
                  </span>
                </button>
              ))}
            </div>
          </section>

          <section className="res-block">
            <div className="res-block__head">
              <h2>工具</h2>
              <span>{tools.length} 个 · 改的是说明文字，停用后调用直接被拒</span>
            </div>
            <div className="res-grid res-grid--compact">
              {tools.map((tool) => (
                <button
                  key={tool.name}
                  type="button"
                  className={`res-card res-card--tool${tool.enabled ? "" : " res-card--off"}`}
                  onClick={() => setActiveKey(tool.name)}
                >
                  <span className="res-card__top">
                    <span className="res-card__name">{tool.label}</span>
                    <span className={`res-chip${tool.access === "write" ? " res-chip--warn" : ""}`}>
                      {ACCESS_LABEL[tool.access] ?? tool.access}
                    </span>
                  </span>
                  <span className="res-card__code">{tool.name}</span>
                  <span className="res-card__desc">{tool.description || "（暂无说明）"}</span>
                  <span className="res-card__meta">
                    {tool.params.length} 参数 · {tool.used_by.length} 技能引用
                    {tool.orphan ? " · 无引用" : ""}
                    {tool.enabled ? "" : " · 已停用"}
                  </span>
                </button>
              ))}
            </div>
          </section>
        </>
      ) : null}

      {activeSkill ? (
        <SkillDrawer
          skill={activeSkill}
          labels={labels}
          onClose={() => setActiveKey("")}
          onRefresh={load}
        />
      ) : null}

      {activeTool ? (
        <ToolDrawer tool={activeTool} onClose={() => setActiveKey("")} onRefresh={load} />
      ) : null}
    </div>
  );
}

function useEscClose(onClose: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
}

function SkillDrawer({
  skill,
  labels,
  onClose,
  onRefresh,
}: {
  skill: ResourceSkill;
  labels: Map<string, string>;
  onClose: () => void;
  onRefresh: () => Promise<void>;
}) {
  const [draft, setDraft] = useState(skill.draft_body || skill.prompt_body);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEscClose(onClose);

  // 保存/发布/丢弃后按最新数据重置，避免"看起来还没保存"。
  useEffect(() => {
    setDraft(skill.draft_body || skill.prompt_body);
    setNote("");
    setError("");
  }, [skill.id, skill.draft_body, skill.prompt_body]);

  const baseline = skill.draft_body || skill.prompt_body;
  const dirty = draft !== baseline;
  const groups = Object.entries(skill.display ?? {});

  async function run(action: () => Promise<unknown>, okText: string) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await action();
      await onRefresh();
      setNote(okText);
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      onClose={onClose}
      title={skill.name}
      closeOnEsc={false}
      bodyClassName="res-drawer__body"
      sub={
        <p>
          {skill.id} · 已发布 v{skill.version} · 分册 {skill.prompt_chars} 字
          {skill.published_at ? ` · ${fmtTime(skill.published_at)}` : ""}
        </p>
      }
    >
          {error ? <p className="res-error">{error}</p> : null}
          {note ? <p className="res-ok">{note}</p> : null}

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>流程提示词</h3>
              <span className="res-sec__hint">只作用于这个技能，发布后下一轮对话生效</span>
            </div>
            <textarea
              className="res-textarea"
              spellCheck={false}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
            <div className="res-actions">
              <span className="res-actions__meta">
                {draft.length} 字{dirty ? " · 未保存" : ""}
              </span>
              <button
                type="button"
                className="adm-btn adm-btn--ghost"
                disabled={busy || !dirty}
                onClick={() => void run(() => api.saveAdminSkillDraft(skill.id, draft), "草稿已保存")}
              >
                存草稿
              </button>
              <button
                type="button"
                className="adm-btn"
                disabled={busy || !skill.has_draft}
                onClick={() => void run(() => api.publishAdminSkill(skill.id), "已发布，下一轮对话生效")}
              >
                发布
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--ghost"
                disabled={busy || !skill.has_draft}
                onClick={() => void run(() => api.discardAdminSkillDraft(skill.id), "草稿已丢弃")}
              >
                丢弃草稿
              </button>
            </div>
          </section>

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>挂载工具</h3>
              <span className="res-sec__hint">{skill.tools.length} 个，按检查顺序</span>
            </div>
            <div className="res-chips">
              {skill.tools.map((name) => (
                <span key={name} className="res-chip res-chip--lg" title={name}>
                  {labels.get(name) ?? name}
                </span>
              ))}
            </div>
          </section>

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>能对客说的字段</h3>
              <span className="res-sec__hint">超出白名单的字段不许出现在回复里</span>
            </div>
            {groups.map(([group, fields]) => (
              <details key={group} className="res-fields">
                <summary>
                  {group} <span>{fields.length}</span>
                </summary>
                <div className="res-chips">
                  {fields.map((field) => (
                    <code key={field} className="res-field">
                      {field}
                    </code>
                  ))}
                </div>
              </details>
            ))}
          </section>

          <section className="res-sec">
            <dl className="res-kv">
              <div>
                <dt>触发条件</dt>
                <dd>{skill.goal}</dd>
              </div>
              <div>
                <dt>需要订单</dt>
                <dd>{skill.requires_order ? "是" : "否"}</dd>
              </div>
              <div>
                <dt>候选上限</dt>
                <dd>{skill.max_candidates}</dd>
              </div>
              <div>
                <dt>最近发布</dt>
                <dd>
                  {skill.published_by || "—"} · {fmtTime(skill.published_at)}
                </dd>
              </div>
              {skill.has_draft ? (
                <div>
                  <dt>草稿</dt>
                  <dd>
                    {skill.draft_updated_by || "—"} · {fmtTime(skill.draft_updated_at)}
                  </dd>
                </div>
              ) : null}
            </dl>
          </section>
    </Drawer>
  );
}

function ToolDrawer({
  tool,
  onClose,
  onRefresh,
}: {
  tool: ResourceTool;
  onClose: () => void;
  onRefresh: () => Promise<void>;
}) {
  const [desc, setDesc] = useState(tool.description);
  const [enabled, setEnabled] = useState(tool.enabled);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEscClose(onClose);

  useEffect(() => {
    setDesc(tool.description);
    setEnabled(tool.enabled);
    setNote("");
    setError("");
  }, [tool.name, tool.description, tool.enabled]);

  const dirty = desc !== tool.description || enabled !== tool.enabled;

  async function save() {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await api.updateAdminTool(tool.name, { description: desc, enabled });
      await onRefresh();
      setNote("已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      onClose={onClose}
      title={tool.label}
      closeOnEsc={false}
      bodyClassName="res-drawer__body"
      sub={
        <p>
          {tool.name} · {ACCESS_LABEL[tool.access] ?? tool.access} · v{tool.version} ·{" "}
          {fmtTime(tool.updated_at)}
        </p>
      }
    >
          {error ? <p className="res-error">{error}</p> : null}
          {note ? <p className="res-ok">{note}</p> : null}

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>说明</h3>
              <span className="res-sec__hint">模型靠这段判断什么时候调它</span>
            </div>
            <textarea
              className="res-textarea res-textarea--short"
              spellCheck={false}
              value={desc}
              placeholder="（暂无说明）"
              onChange={(event) => setDesc(event.target.value)}
            />
          </section>

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>参数</h3>
              <span className="res-sec__hint">从代码签名读出，不可编辑</span>
            </div>
            <table className="res-param-table">
              <thead>
                <tr>
                  <th>参数</th>
                  <th>类型</th>
                  <th>必填</th>
                  <th>说明</th>
                </tr>
              </thead>
              <tbody>
                {tool.params.length ? (
                  tool.params.map((param) => (
                    <tr key={param.name}>
                      <td>
                        <code>{param.name}</code>
                      </td>
                      <td>{param.type}</td>
                      <td>{param.required ? "是" : "否"}</td>
                      <td>{param.desc}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="res-param-table__empty">
                      无参数
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>状态</h3>
              <span className="res-sec__hint">停用后调用会被直接拒绝</span>
            </div>
            <label className="res-switch">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(event) => setEnabled(event.target.checked)}
              />
              <span>{enabled ? "启用中" : "已停用"}</span>
            </label>
          </section>

          <section className="res-sec">
            <div className="res-sec__head">
              <h3>被谁引用</h3>
              <span className="res-sec__hint">
                {tool.orphan ? "没有技能引用它，等于死代码" : `${tool.used_by.length} 个技能`}
              </span>
            </div>
            <div className="res-chips">
              {tool.used_by.length ? (
                tool.used_by.map((name) => (
                  <span key={name} className="res-chip res-chip--lg">
                    {name}
                  </span>
                ))
              ) : (
                <span className="res-empty-inline">无</span>
              )}
            </div>
          </section>

          <div className="res-actions res-actions--end">
            <button type="button" className="adm-btn" disabled={busy || !dirty} onClick={() => void save()}>
              保存
            </button>
          </div>
    </Drawer>
  );
}
