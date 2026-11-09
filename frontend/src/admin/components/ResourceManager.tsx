// 资源管理器：skills / tools / 知识库 共用的「左列表 + 右详情」管理界面
// 节点页（只看本节点挂的资源）和三个独立配置页（看全量）都用它。
import { useState } from "react";
import { CONFIG_KB_FILES, CONFIG_SKILLS, CONFIG_TOOL_LIST } from "../data/configmodel";
import "../pages/config.css";

export type ResKind = "skills" | "tools" | "kb";

export type SkillItem = {
  name: string;
  trigger: string;
  md: string;
  tools: string[];
  temperature: string;
  maxTokens: number;
  version: string;
  path: string;
  on: boolean;
};

export type ToolItem = {
  name: string;
  usedBy: string;
  desc: string;
  access: string;
  code: string;
  version: string;
  path: string;
  on: boolean;
};

export type KbItem = {
  name: string;
  content: string;
  size: string;
  updated: string;
  version: string;
  path: string;
  on: boolean;
};

export type ResourceSets = { skills: SkillItem[]; tools: ToolItem[]; kb: KbItem[] };

// 示例后端跑在本机这个目录，位置字段显示成完整 file:// URL，方便对照真实文件
const PROJECT_ROOT = "C:\\Users\\linzhenghao\\DeskBox\\我的桌面 (2)\\本地宝客服chatbot\\frontend";

export function toFileUrl(relativePath: string) {
  const absolute = `${PROJECT_ROOT}\\${relativePath.replace(/^[\\/]+/, "")}`.replace(/\\/g, "/");
  return `file:///${encodeURI(absolute)}`;
}

const RES_LABELS: Record<ResKind, string> = { skills: "skills", tools: "tools", kb: "知识库" };

/** names 传了就只取这些，不传取全量 */
export function buildSkills(names?: string[]): SkillItem[] {
  return CONFIG_SKILLS.filter((item) => !names || names.includes(item.name)).map((item) => ({
    name: item.name,
    trigger: item.trigger,
    md: item.md,
    tools: [...item.tools],
    temperature: item.temperature,
    maxTokens: item.maxTokens,
    version: item.version,
    path: item.path,
    on: item.status === "已启用",
  }));
}

export function buildTools(names?: string[]): ToolItem[] {
  return CONFIG_TOOL_LIST.filter((item) => !names || names.includes(item.name)).map((item) => ({
    name: item.name,
    usedBy: item.usedBy.join(" / "),
    desc: item.desc,
    access: item.access,
    code: item.code,
    version: item.version,
    path: item.path,
    on: true,
  }));
}

export function buildKb(names?: string[]): KbItem[] {
  return CONFIG_KB_FILES.filter((item) => !names || names.includes(item.name)).map((item) => ({
    name: item.name,
    content: item.content,
    size: item.size,
    updated: item.updated,
    version: item.version,
    path: item.path,
    on: item.enabled,
  }));
}

export default function ResourceManager({
  initial,
  kinds = ["skills", "tools", "kb"],
}: {
  initial: Partial<ResourceSets>;
  kinds?: ResKind[];
}) {
  const [kind, setKind] = useState<ResKind>(kinds[0]);
  const [picked, setPicked] = useState<Record<ResKind, number>>({ skills: 0, tools: 0, kb: 0 });
  const [pages, setPages] = useState<Record<ResKind, number>>({ skills: 0, tools: 0, kb: 0 });
  const [note, setNote] = useState("");

  const [skills, setSkills] = useState<SkillItem[]>(initial.skills ?? []);
  const [tools, setTools] = useState<ToolItem[]>(initial.tools ?? []);
  const [kb, setKb] = useState<KbItem[]>(initial.kb ?? []);

  const lists = { skills, tools, kb } as const;
  const current = lists[kind];
  const selected = Math.min(picked[kind], Math.max(current.length - 1, 0));

  // 左列表分页：每页 4 个，三种类型各自记住页码
  const PAGE_SIZE = 4;
  const pageCount = Math.max(1, Math.ceil(current.length / PAGE_SIZE));
  const page = Math.min(pages[kind], pageCount - 1);
  const start = page * PAGE_SIZE;
  const rows = current.slice(start, start + PAGE_SIZE);
  const goPage = (delta: number) => {
    const next = Math.max(0, Math.min(pageCount - 1, page + delta));
    setPages((map) => ({ ...map, [kind]: next }));
    setPicked((map) => ({ ...map, [kind]: Math.min(next * PAGE_SIZE, Math.max(current.length - 1, 0)) }));
  };

  const toggle = (index: number) => {
    if (kind === "skills") setSkills((list) => list.map((item, i) => (i === index ? { ...item, on: !item.on } : item)));
    if (kind === "tools") setTools((list) => list.map((item, i) => (i === index ? { ...item, on: !item.on } : item)));
    if (kind === "kb") setKb((list) => list.map((item, i) => (i === index ? { ...item, on: !item.on } : item)));
  };

  const remove = (index: number) => {
    const drop = <T,>(list: T[]) => list.filter((_, i) => i !== index);
    if (kind === "skills") setSkills(drop);
    if (kind === "tools") setTools(drop);
    if (kind === "kb") setKb(drop);
    setPicked((map) => ({ ...map, [kind]: Math.max(0, index - 1) }));
    setNote("已删除（示例数据，刷新后恢复）");
  };

  const add = () => {
    const nextIndex = current.length;
    if (kind === "skills") {
      setSkills((list) => [
        ...list,
        { name: "新技能", trigger: "", md: "# 新技能\n\n1. ", tools: [], temperature: "0.2", maxTokens: 800, version: "v1 · 新建", path: "skills/new_skill.md", on: true },
      ]);
    }
    if (kind === "tools") {
      setTools((list) => [
        ...list,
        { name: "新工具", usedBy: "", desc: "", access: "只读", code: "def new_tool() -> dict:\n    return {}", version: "v1 · 新建", path: "tools/new_tool.py", on: true },
      ]);
    }
    if (kind === "kb") {
      setKb((list) => [...list, { name: "新文件.md", content: "", size: "0 KB", updated: "刚刚", version: "v1", path: "kb/new_file.md", on: true }]);
    }
    setPicked((map) => ({ ...map, [kind]: nextIndex }));
    setPages((map) => ({ ...map, [kind]: Math.floor(nextIndex / PAGE_SIZE) }));
    setNote("已新增，先填内容再保存");
  };

  const updateSkill = (patch: Partial<SkillItem>) =>
    setSkills((list) => list.map((item, i) => (i === selected ? { ...item, ...patch } : item)));
  const updateTool = (patch: Partial<ToolItem>) =>
    setTools((list) => list.map((item, i) => (i === selected ? { ...item, ...patch } : item)));
  const updateKb = (patch: Partial<KbItem>) =>
    setKb((list) => list.map((item, i) => (i === selected ? { ...item, ...patch } : item)));

  const toggleSkillTool = (toolName: string) => {
    const skill = skills[selected];
    if (!skill) return;
    updateSkill({
      tools: skill.tools.includes(toolName) ? skill.tools.filter((item) => item !== toolName) : [...skill.tools, toolName],
    });
  };

  // 浏览器不允许 http 页面直接打开 file://，拦下来就把路径复制到剪贴板
  const openPath = (url: string) => {
    const win = window.open(url, "_blank");
    if (!win) {
      void navigator.clipboard?.writeText(decodeURI(url));
      setNote("浏览器不允许网页直接打开本地文件夹；完整路径已复制，粘到资源管理器地址栏回车即可");
    } else {
      setNote("已在新窗口尝试打开该文件");
    }
  };

  return (
    <section className="adm-card cfg-res" aria-label="skills、tools、知识库">
      <div className="cfg-res__body">
        {/* 左：类型切换 + 列表（启用状态、翻页、新增） */}
        <aside className="cfg-res__list" aria-label="资源列表">
          {kinds.length > 1 ? (
            <nav className="cfg-seg cfg-res__kind-tabs" aria-label="资源类型">
              {kinds.map((item) => (
                <button
                  type="button"
                  key={item}
                  className={`cfg-res__kind-tab${kind === item ? " is-active" : ""}`}
                  aria-current={kind === item ? "true" : undefined}
                  onClick={() => {
                    setKind(item);
                    setNote("");
                  }}
                >
                  {RES_LABELS[item]}
                </button>
              ))}
            </nav>
          ) : null}

          <div className="cfg-res__list-head">
            <span>共 {current.length} 个</span>
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={add}>
              ＋ 新增
            </button>
          </div>

          <div className="cfg-res__rows">
            {rows.length === 0 ? (
              <p className="cfg-asset-empty">还没有资源，点「＋ 新增」加一个。</p>
            ) : (
              rows.map((item, offset) => {
                const index = start + offset;
                return (
                  <div className={index === selected ? "cfg-res__row is-active" : "cfg-res__row"} key={`${kind}-${item.name}-${index}`}>
                    <button type="button" className="cfg-res__pick" onClick={() => setPicked((map) => ({ ...map, [kind]: index }))}>
                      <b>{item.name}</b>
                      <small>
                        {kind === "skills"
                          ? (item as SkillItem).version
                          : kind === "tools"
                            ? (item as ToolItem).version
                            : `${(item as KbItem).size} · ${(item as KbItem).updated}`}
                      </small>
                    </button>
                    <span className={item.on ? "cfg-res__state is-on" : "cfg-res__state"}>{item.on ? "已启用" : "已停用"}</span>
                  </div>
                );
              })
            )}
          </div>

          <div className="cfg-res__pager">
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" disabled={page === 0} onClick={() => goPage(-1)}>
              上一页
            </button>
            <span>
              {page + 1} / {pageCount}
            </span>
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" disabled={page >= pageCount - 1} onClick={() => goPage(1)}>
              下一页
            </button>
          </div>
        </aside>

        {/* 右：详情 —— 启用开关 + 该类型全部属性 */}
        <div className="cfg-res__detail">
          {current.length === 0 ? (
            <p className="cfg-asset-empty">这个节点还没有挂{kind === "skills" ? "技能" : kind === "tools" ? "工具" : "知识文件"}。</p>
          ) : (
            <>
              <div className="cfg-res__detail-head">
                <div>
                  <b>{current[selected]?.name}</b>
                  <small>
                    {kind === "skills" ? "技能" : kind === "tools" ? "工具" : "知识文件"} · {current[selected]?.on ? "已启用" : "已停用"}
                  </small>
                </div>
                <div className="cfg-res__detail-switch">
                  <span>{current[selected]?.on ? "已启用" : "已停用"}</span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={current[selected]?.on ?? false}
                    aria-label={`${current[selected]?.on ? "停用" : "启用"} ${current[selected]?.name ?? ""}`}
                    className={`switch${current[selected]?.on ? " is-on" : ""}`}
                    onClick={() => toggle(selected)}
                  />
                </div>
              </div>

              {kind === "skills" ? (
                <SkillDetail
                  skill={skills[selected]}
                  note={note}
                  onUpdate={updateSkill}
                  onToggleTool={toggleSkillTool}
                  onDelete={() => remove(selected)}
                  onSave={() => setNote(`已保存 ${skills[selected]?.name}`)}
                  onTest={() => setNote(`测试通过：${skills[selected]?.name} 能正常跑完 · 1.2 秒`)}
                  onOpenPath={openPath}
                />
              ) : kind === "tools" ? (
                <ToolDetail
                  tool={tools[selected]}
                  note={note}
                  onUpdate={updateTool}
                  onDelete={() => remove(selected)}
                  onSave={() => setNote(`已保存 ${tools[selected]?.name} 的代码`)}
                  onOpenPath={openPath}
                  onCancel={() => {
                    const origin = CONFIG_TOOL_LIST.find((item) => item.name === tools[selected]?.name);
                    if (origin) updateTool({ code: origin.code });
                    setNote("已取消，恢复到最后一次保存的代码");
                  }}
                />
              ) : (
                <KbDetail
                  file={kb[selected]}
                  note={note}
                  onUpdate={updateKb}
                  onDelete={() => remove(selected)}
                  onSave={() => setNote(`已保存 ${kb[selected]?.name} 的原文`)}
                  onImport={() => setNote("已导入：示例项目里没有真的文件上传，这里只演示流程")}
                  onOpenPath={openPath}
                />
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}

function SkillDetail({
  skill,
  note,
  onUpdate,
  onToggleTool,
  onDelete,
  onSave,
  onTest,
  onOpenPath,
}: {
  skill: SkillItem;
  note: string;
  onUpdate: (patch: Partial<SkillItem>) => void;
  onToggleTool: (name: string) => void;
  onDelete: () => void;
  onSave: () => void;
  onTest: () => void;
  onOpenPath: (url: string) => void;
}) {
  if (!skill) return null;
  return (
    <>
      <div className="cfg-res__cols">
      <div className="cfg-res__col">
      <div className="cfg-form-grid">
        <label className="cfg-field">
          <span>技能名字</span>
          <input className="adm-input" value={skill.name} onChange={(event) => onUpdate({ name: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>版本</span>
          <input className="adm-input" value={skill.version} onChange={(event) => onUpdate({ version: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>温度</span>
          <input className="adm-input" value={skill.temperature} onChange={(event) => onUpdate({ temperature: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>最大输出 tokens</span>
          <input
            className="adm-input"
            type="number"
            value={skill.maxTokens}
            onChange={(event) => onUpdate({ maxTokens: Number(event.target.value) })}
          />
        </label>
        <div className="cfg-field cfg-field--wide">
          <span>位置（完整 URL）</span>
          <div className="cfg-path">
            <input className="adm-input mono" readOnly value={toFileUrl(skill.path)} />
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => onOpenPath(toFileUrl(skill.path))}>
              打开文件夹
            </button>
          </div>
        </div>
        <label className="cfg-field cfg-field--wide">
          <span>触发条件</span>
          <input className="adm-input" value={skill.trigger} onChange={(event) => onUpdate({ trigger: event.target.value })} />
        </label>
      </div>

      <div className="cfg-field">
        <span>用到的 tools</span>
        <div className="cfg-chips">
          {CONFIG_TOOL_LIST.map((tool) => {
            const on = skill.tools.includes(tool.name);
            return (
              <button
                type="button"
                key={tool.name}
                className={on ? "cfg-chip is-on" : "cfg-chip"}
                aria-pressed={on}
                onClick={() => onToggleTool(tool.name)}
              >
                {tool.name}
              </button>
            );
          })}
        </div>
      </div>

      </div>
      <div className="cfg-res__col">
      <label className="cfg-field cfg-res__fill">
        <span>技能说明（SKILL.md）</span>
        <textarea className="adm-input cfg-res__code" value={skill.md} onChange={(event) => onUpdate({ md: event.target.value })} />
      </label>
      </div>
      </div>

      <div className="cfg-node-actions">
        <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={onSave}>
          保存
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onTest}>
          测试
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onDelete}>
          删除
        </button>
        {note ? <span className="cfg-node-saved">{note}</span> : null}
      </div>
    </>
  );
}

function ToolDetail({
  tool,
  note,
  onUpdate,
  onDelete,
  onSave,
  onCancel,
  onOpenPath,
}: {
  tool: ToolItem;
  note: string;
  onUpdate: (patch: Partial<ToolItem>) => void;
  onDelete: () => void;
  onSave: () => void;
  onCancel: () => void;
  onOpenPath: (url: string) => void;
}) {
  if (!tool) return null;
  return (
    <>
      <div className="cfg-res__cols">
      <div className="cfg-res__col">
      <div className="cfg-form-grid">
        <label className="cfg-field">
          <span>名字</span>
          <input className="adm-input" value={tool.name} onChange={(event) => onUpdate({ name: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>正在使用的 LLM 节点</span>
          <input className="adm-input" value={tool.usedBy} onChange={(event) => onUpdate({ usedBy: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>访问权限</span>
          <select className="adm-input" value={tool.access} onChange={(event) => onUpdate({ access: event.target.value })}>
            <option value="只读">只读</option>
            <option value="写入">写入</option>
          </select>
        </label>
        <label className="cfg-field">
          <span>版本</span>
          <input className="adm-input" value={tool.version} onChange={(event) => onUpdate({ version: event.target.value })} />
        </label>
        <div className="cfg-field cfg-field--wide">
          <span>位置（完整 URL）</span>
          <div className="cfg-path">
            <input className="adm-input mono" readOnly value={toFileUrl(tool.path)} />
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => onOpenPath(toFileUrl(tool.path))}>
              打开文件夹
            </button>
          </div>
        </div>
        <label className="cfg-field cfg-field--wide">
          <span>描述</span>
          <input className="adm-input" value={tool.desc} onChange={(event) => onUpdate({ desc: event.target.value })} />
        </label>
      </div>

      </div>
      <div className="cfg-res__col">
      <label className="cfg-field cfg-res__fill">
        <span>源代码</span>
        <textarea className="adm-input cfg-res__code mono" value={tool.code} onChange={(event) => onUpdate({ code: event.target.value })} />
      </label>
      </div>
      </div>

      <div className="cfg-node-actions">
        <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={onSave}>
          保存
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onCancel}>
          取消
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onDelete}>
          删除
        </button>
        {note ? <span className="cfg-node-saved">{note}</span> : null}
      </div>
    </>
  );
}

function KbDetail({
  file,
  note,
  onUpdate,
  onDelete,
  onSave,
  onImport,
  onOpenPath,
}: {
  file: KbItem;
  note: string;
  onUpdate: (patch: Partial<KbItem>) => void;
  onDelete: () => void;
  onSave: () => void;
  onImport: () => void;
  onOpenPath: (url: string) => void;
}) {
  if (!file) return null;
  return (
    <>
      <div className="cfg-res__cols">
      <div className="cfg-res__col">
      <div className="cfg-form-grid">
        <label className="cfg-field">
          <span>文件</span>
          <input className="adm-input mono" value={file.name} onChange={(event) => onUpdate({ name: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>版本</span>
          <input className="adm-input" value={file.version} onChange={(event) => onUpdate({ version: event.target.value })} />
        </label>
        <div className="cfg-field cfg-field--wide">
          <span>位置（完整 URL）</span>
          <div className="cfg-path">
            <input className="adm-input mono" readOnly value={toFileUrl(file.path)} />
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => onOpenPath(toFileUrl(file.path))}>
              打开文件夹
            </button>
          </div>
        </div>
        <label className="cfg-field">
          <span>大小</span>
          <input className="adm-input" value={file.size} onChange={(event) => onUpdate({ size: event.target.value })} />
        </label>
        <label className="cfg-field">
          <span>更新时间</span>
          <input className="adm-input" value={file.updated} onChange={(event) => onUpdate({ updated: event.target.value })} />
        </label>
      </div>

      </div>
      <div className="cfg-res__col">
      <label className="cfg-field cfg-res__fill">
        <span>原文（可直接改）</span>
        <textarea className="adm-input cfg-res__code" value={file.content} onChange={(event) => onUpdate({ content: event.target.value })} />
      </label>
      </div>
      </div>

      <div className="cfg-node-actions">
        <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={onSave}>
          保存
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onImport}>
          导入
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onDelete}>
          删除
        </button>
        {note ? <span className="cfg-node-saved">{note}</span> : null}
      </div>
    </>
  );
}
