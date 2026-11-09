// 运营中心 · 配置 · LLM 节点：四个节点（safety / route / think / respond）共用一页，
// 页内切换节点；每个节点页内平铺 LLM 配置 / 提示词管理 / 挂载资源。
import { useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { AdminSubtabs } from "../AdminSubnav";
import {
  LLM_NODES,
  SAVED_MODELS,
  type LlmModelSlot,
  type LlmNodeDef,
} from "../data/configmodel";
import ResourceManager, { buildKb, buildSkills, buildTools } from "../components/ResourceManager";
import "./config.css";

export default function ConfigLlmNode() {
  const { node: nodeKey } = useParams();
  const node = LLM_NODES.find((item) => item.key === nodeKey);

  if (!node) return <Navigate to="/admin/config/llm/safety" replace />;

  return (
    <div className="adm-page cfg-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">{node.name}</h1>
      </div>
      <AdminSubtabs />

      <div className="cfg-stack">
        <ModelPanel key={`${node.key}-model`} slots={node.model.slots} />
        <PromptPanel key={`${node.key}-prompt`} node={node} />
        <ResourcePanel key={`${node.key}-res`} node={node} />
      </div>
    </div>
  );
}

/* ---------- 1 LLM 配置：主槽位 + 三个降级槽位，每个槽位一套完整参数 ---------- */

function ModelPanel({ slots: initialSlots }: { slots: LlmModelSlot[] }) {
  // ?? [] 是防白屏兜底：dev server 缓存到旧数据时 slots 可能是 undefined
  const [slots, setSlots] = useState<LlmModelSlot[]>(initialSlots ?? []);
  const [active, setActive] = useState(0);
  const [note, setNote] = useState("");

  const slot = slots[active];
  const saved = SAVED_MODELS.find((item) => item.id === slot?.modelId);
  const update = (patch: Partial<LlmModelSlot>) => {
    setSlots((list) => list.map((item, index) => (index === active ? { ...item, ...patch } : item)));
    setNote("");
  };

  if (!slot) return null;

  return (
    <section className="cfg-panel" aria-label="LLM 配置">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">LLM 配置</h2>
        <nav className="cfg-seg" aria-label="LLM 槽位">
          {slots.map((item, index) => (
            <button
              type="button"
              key={item.label}
              className={`cfg-seg__item${index === active ? " is-active" : ""}`}
              aria-current={index === active ? "true" : undefined}
              onClick={() => {
                setActive(index);
                setNote("");
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </div>

      <div className="cfg-panel__body">
        <div className="cfg-form-grid">
          <label className="cfg-field cfg-field--span2">
            <span>模型（从已存模型选）</span>
            <select className="adm-input" value={slot.modelId} onChange={(event) => update({ modelId: event.target.value })}>
              {SAVED_MODELS.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <label className="cfg-field">
            <span>提供方</span>
            <input className="adm-input" readOnly value={saved?.provider ?? "—"} />
          </label>
          <label className="cfg-field">
            <span>模型名</span>
            <input className="adm-input mono" readOnly value={saved?.model ?? "—"} />
          </label>
          <label className="cfg-field cfg-field--span2">
            <span>Base URL</span>
            <input
              className="adm-input mono"
              value={slot.baseUrl}
              placeholder={saved?.baseUrl ?? "https://"}
              onChange={(event) => update({ baseUrl: event.target.value })}
            />
          </label>
          <label className="cfg-field cfg-field--span2">
            <span>API Key</span>
            <input
              className="adm-input mono"
              type="password"
              value={slot.apiKey}
              placeholder="留空表示用已存模型的密钥"
              onChange={(event) => update({ apiKey: event.target.value })}
            />
          </label>
          <label className="cfg-field">
            <span>超时</span>
            <input className="adm-input" value={slot.timeout} onChange={(event) => update({ timeout: event.target.value })} />
          </label>
          <label className="cfg-field">
            <span>温度</span>
            <input
              className="adm-input"
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={slot.temperature}
              onChange={(event) => update({ temperature: event.target.value })}
            />
          </label>
          <label className="cfg-field">
            <span>思考强度</span>
            <select
              className="adm-input"
              value={slot.reasoning}
              onChange={(event) => update({ reasoning: event.target.value as LlmModelSlot["reasoning"] })}
            >
              <option value="低">低</option>
              <option value="中">中</option>
              <option value="高">高</option>
            </select>
          </label>
          <label className="cfg-field">
            <span>最大输出 tokens</span>
            <input
              className="adm-input"
              type="number"
              min={100}
              max={8000}
              step={100}
              value={slot.maxTokens}
              onChange={(event) => update({ maxTokens: Number(event.target.value) })}
            />
          </label>
          <label className="cfg-field cfg-field--wide">
            <span>备注（什么时候用这个槽位）</span>
            <input className="adm-input" value={slot.note} onChange={(event) => update({ note: event.target.value })} />
          </label>
        </div>
      </div>

      <div className="cfg-panel__foot">
        <button type="button" className="adm-btn adm-btn--primary" onClick={() => setNote(`已保存 ${slot.label} 的配置`)}>
          保存
        </button>
        <button
          type="button"
          className="adm-btn"
          onClick={() => setNote(`${slot.label} 连接正常 · ${saved?.label ?? "未选模型"}`)}
        >
          测试连接
        </button>
        {note ? <span className="cfg-inline-note">{note}</span> : null}
      </div>
    </section>
  );
}

/* ---------- 2 提示词管理：左版本列表 / 右编辑区 ---------- */

function PromptPanel({ node }: { node: LlmNodeDef }) {
  const currentIndex = Math.max(0, node.versions.findIndex((item) => item.isCurrent));
  const [names, setNames] = useState(() => node.versions.map((item) => item.label));
  const [bodies, setBodies] = useState(() => node.versions.map((item) => item.prompt ?? node.prompt));
  const [active, setActive] = useState(currentIndex);
  const [note, setNote] = useState("");

  const pick = (index: number) => {
    setActive(index);
    setNote("");
  };

  return (
    <section className="cfg-panel" aria-label="提示词管理">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">提示词管理</h2>
      </div>

      <div className="cfg-panel__body cfg-prompt-layout">
        {/* 左：版本列表 */}
        <div className="cfg-version-list" aria-label="版本列表">
          {node.versions.map((version, index) => (
            <button
              type="button"
              key={version.label + index}
              className={`cfg-version${index === active ? " is-active" : ""}`}
              aria-current={index === active ? "true" : undefined}
              onClick={() => pick(index)}
            >
              <b>{names[index]}</b>
              <small>{version.meta}</small>
              {version.status ? (
                <span className={`adm-state adm-state--${version.tone}`}>
                  <i className="adm-state__dot" />
                  {version.status}
                </span>
              ) : null}
            </button>
          ))}
        </div>

        {/* 右：当前版本的提示词框 */}
        <div className="cfg-prompt-editor">
          <label className="cfg-field">
            <span>版本名</span>
            <input
              className="adm-input"
              value={names[active] ?? ""}
              onChange={(event) => {
                const value = event.target.value;
                setNames((list) => list.map((item, index) => (index === active ? value : item)));
                setNote("");
              }}
            />
          </label>
          <label className="cfg-field cfg-field--grow">
            <span>提示词</span>
            <textarea
              className="adm-input cfg-node-prompt"
              value={bodies[active] ?? ""}
              onChange={(event) => {
                const value = event.target.value;
                setBodies((list) => list.map((item, index) => (index === active ? value : item)));
                setNote("");
              }}
              aria-label={`${names[active] ?? node.name} 提示词正文`}
            />
          </label>
          <p className="cfg-node-vars">变量：{node.variables} · 调用时注入</p>
          <div className="cfg-node-actions">
            <button type="button" className="adm-btn adm-btn--primary" onClick={() => setNote(`已保存 ${names[active]} 的修改`)}>
              保存
            </button>
            <button
              type="button"
              className="adm-btn"
              onClick={() => setNote(`已在项目里用 ${names[active]} 跑通一次（示例结果，不产生真实调用）`)}
            >
              运行
            </button>
            <button type="button" className="adm-btn" onClick={() => setNote("与上一版对比：新增 2 行、删除 1 行")}>
              查看差异
            </button>
            {note ? <span className="cfg-inline-note">{note}</span> : null}
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------- 3 挂载资源：skills / tools / 知识库（共用 ResourceManager） ---------- */

function ResourcePanel({ node }: { node: LlmNodeDef }) {
  return (
    <section className="cfg-panel cfg-panel--res" aria-label="挂载资源">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">挂载资源</h2>
      </div>
      <ResourceManager
        initial={{ skills: buildSkills(node.skills), tools: buildTools(node.tools), kb: buildKb(node.kb) }}
      />
    </section>
  );
}
