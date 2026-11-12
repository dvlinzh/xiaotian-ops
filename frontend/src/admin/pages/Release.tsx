// 配置快照 · 发布版本：配置快照的存取、删除与回滚（原「系统 · 版本与发布」页，收进配置组）。
// 版本清单、发布、删除与回滚接真实接口（/api/admin/releases）；对比数据仍是演示数据，块内标明。
import { useCallback, useEffect, useState } from "react";

import { api } from "../../api";
import type { ReleaseSnapshot, ReleaseSnapshotContent } from "../../types";
import { RELEASE_COMPARE, RELEASE_COMPARE_META } from "../data/release";
import "./release.css";

const fmtTime = (iso: string): string => {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

type NodeOverride = ReleaseSnapshotContent["llm_nodes"][string];

/** 节点覆盖值的展示文案；没有覆盖就是用代码默认值 */
const nodeText = (node: NodeOverride | undefined): string => {
  if (!node) return "用默认值";
  const parts: string[] = [];
  if (node.model) parts.push(node.model);
  if (node.temperature != null) parts.push(`temp ${node.temperature}`);
  if (node.max_tokens != null) parts.push(`max ${node.max_tokens}`);
  if (node.timeout_s != null) parts.push(`${node.timeout_s}s`);
  if (node.enabled === false) parts.push("已停用");
  return parts.length ? parts.join(" · ") : "用默认值";
};

export default function ReleaseSnapshots() {
  const [snapshots, setSnapshots] = useState<ReleaseSnapshot[]>([]);
  const [current, setCurrent] = useState<ReleaseSnapshotContent | null>(null);
  const [agentVersion, setAgentVersion] = useState("");
  const [version, setVersion] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");

  const load = useCallback(async () => {
    try {
      const [list, cur, health] = await Promise.all([
        api.getReleaseSnapshots(),
        api.getReleaseCurrent(),
        api.health(),
      ]);
      setSnapshots(list.snapshots);
      setCurrent(cur.content);
      setAgentVersion(health.version);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "快照加载失败");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // 列表按 id 倒序，第一条就是最近一次发布
  const latest = snapshots[0] ?? null;
  const nodeRows = Object.entries(current?.llm_nodes ?? {});

  const publish = async () => {
    setBusy(true);
    setError("");
    setFlash("");
    try {
      const res = await api.createReleaseSnapshot({
        name: version.trim(),
        note: note.trim(),
      });
      setFlash(`已存快照 ${res.snapshot.version}`);
      setVersion("");
      setNote("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "存快照失败");
    } finally {
      setBusy(false);
    }
  };

  const rollback = async (snapshot: ReleaseSnapshot) => {
    const confirmed = window.confirm(
      `回滚到 ${snapshot.version}？当前配置会先自动存一份，回滚后还能再回滚。`,
    );
    if (!confirmed) return;
    setBusy(true);
    setError("");
    setFlash("");
    try {
      const res = await api.rollbackReleaseSnapshot(snapshot.id);
      const result = res.rollback;
      setFlash(
        `已回滚到 ${result.restored_from}：改了 ${result.changed_settings.length} 项配置、${result.changed_nodes.length} 个节点`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "回滚失败");
    } finally {
      setBusy(false);
    }
  };

  const removeSnapshot = async (snapshot: ReleaseSnapshot) => {
    const confirmed = window.confirm(`删掉快照 ${snapshot.version}？删了就不能回滚到它。`);
    if (!confirmed) return;
    setBusy(true);
    setError("");
    setFlash("");
    try {
      await api.deleteReleaseSnapshot(snapshot.id);
      setFlash(`已删掉快照 ${snapshot.version}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除快照失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="cfg-panel cfg-panel--rel rel-page" aria-label="发布版本">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">发布版本</h2>
        <span className="cfg-node-vars">存快照即发布，可回滚</span>
      </div>

      <div className="cfg-panel__body">
        <section className="rel-panel rel-live" aria-label="当前线上状态">
          <span className="adm-state adm-state--ok">
            <i className="adm-state__dot" />
            线上
          </span>
          <span className="rel-live__ver">
            Agent <b>{agentVersion || "—"}</b>
          </span>
          <span className="rel-live__sep" aria-hidden="true">
            ·
          </span>
          <span className="rel-live__meta">
            模型 <b>{current?.app_settings.llm_model || "默认"}</b>
          </span>
          <span className="rel-live__sep" aria-hidden="true">
            ·
          </span>
          <span className="rel-live__meta">
            当前快照 <b>{latest ? latest.version : "未发布"}</b>
          </span>
          <span className="rel-live__spacer" />
          <button
            className="adm-btn adm-btn--sm"
            type="button"
            disabled={!latest || busy}
            title={latest ? `回滚到 ${latest.version}` : "还没有发布过快照"}
            onClick={() => latest && void rollback(latest)}
          >
            回滚到上一版
          </button>
        </section>

        <div className="rel-main">
          <section className="rel-panel rel-inventory" aria-label="版本清单">
            <div className="rel-panel__head">
              <h2 className="rel-panel__title">版本清单</h2>
              <span className="rel-panel__hint">每次发布存一份配置快照，可回滚</span>
            </div>
            <table className="rel-table">
              <thead>
                <tr>
                  <th scope="col">版本</th>
                  <th scope="col">说明</th>
                  <th scope="col">操作人</th>
                  <th scope="col">时间</th>
                  <th scope="col" className="rel-table__ops-head">
                    操作
                  </th>
                </tr>
              </thead>
              <tbody>
                {snapshots.length === 0 ? (
                  <tr>
                    <td colSpan={5}>还没有发布过快照。改完配置后在右边「存快照」。</td>
                  </tr>
                ) : null}
                {snapshots.map((item) => (
                  <tr key={item.id}>
                    <td className="rel-mono">{item.version}</td>
                    <td>
                      {item.name || item.note || "—"}
                      {item.rollback_of ? (
                        <span className="rel-dim">（回滚前自动存档）</span>
                      ) : null}
                    </td>
                    <td>{item.created_by_name || "—"}</td>
                    <td className="rel-dim rel-num">{fmtTime(item.created_at)}</td>
                    <td className="rel-table__ops">
                      <button
                        className="rel-link"
                        type="button"
                        disabled={busy}
                        onClick={() => void rollback(item)}
                      >
                        回滚到此版
                      </button>
                      <button
                        className="rel-link"
                        type="button"
                        disabled={busy}
                        onClick={() => void removeSnapshot(item)}
                      >
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="rel-panel rel-publish" aria-label="发布">
            <div className="rel-panel__head">
              <h2 className="rel-panel__title">发布</h2>
              <span className="adm-state adm-state--ok">
                <i className="adm-state__dot" />
                存快照
              </span>
            </div>

            <label className="rel-field rel-field--stack">
              <span className="rel-field__label">版本名称（可留空）</span>
              <input
                className="adm-input rel-field__input"
                type="text"
                value={version}
                placeholder="例如：思考节点 v3 上线"
                onChange={(event) => setVersion(event.target.value)}
              />
            </label>

            <label className="rel-field rel-field--stack">
              <span className="rel-field__label">发布说明</span>
              <input
                className="adm-input rel-field__input"
                type="text"
                value={note}
                placeholder="这次改了什么"
                onChange={(event) => setNote(event.target.value)}
              />
            </label>

            <ul className="rel-checks">
              <li className="rel-check">
                <span className="rel-check__label">模型</span>
                <span className="rel-num rel-check__value">
                  {current?.app_settings.llm_model || "默认"}
                </span>
                <span className="adm-state adm-state--ok">
                  <i className="adm-state__dot" />
                  线上
                </span>
              </li>
              {nodeRows.length === 0 ? (
                <li className="rel-check">
                  <span className="rel-check__label">LLM 节点</span>
                  <span className="rel-num rel-check__value">都用代码默认值</span>
                  <span className="adm-state adm-state--ok">
                    <i className="adm-state__dot" />
                    线上
                  </span>
                </li>
              ) : null}
              {nodeRows.map(([nodeId, node]) => (
                <li className="rel-check" key={nodeId}>
                  <span className="rel-check__label">节点 · {nodeId}</span>
                  <span className="rel-num rel-check__value">{nodeText(node)}</span>
                  <span className="adm-state adm-state--ok">
                    <i className="adm-state__dot" />
                    线上
                  </span>
                </li>
              ))}
            </ul>

            <div className="rel-publish__foot">
              <button
                className="adm-btn adm-btn--sm adm-btn--primary"
                type="button"
                disabled={busy}
                onClick={() => void publish()}
              >
                {busy ? "处理中…" : "存快照"}
              </button>
              <span className="rel-publish__hint">
                快照只含运行时可改的配置；提示词与工具开关在代码里，改它们要发版。
              </span>
            </div>
            {flash ? <p className="rel-flash">{flash}</p> : null}
            {error ? <p className="rel-error">{error}</p> : null}
          </section>
        </div>

        <section className="rel-panel rel-compare" aria-label="对比数据">
          <div className="rel-panel__head">
            <h2 className="rel-panel__title">对比数据</h2>
            <span className="rel-panel__hint">
              示例数据 · 非实测 · {RELEASE_COMPARE_META.hint}
            </span>
          </div>
          <div className="rel-compare__grid">
            {RELEASE_COMPARE.map((row) => (
              <div className="rel-metric" key={row.name}>
                <div className="rel-metric__head">
                  <span>{row.name}</span>
                  <span className={`rel-num rel-delta rel-delta--${row.tone}`}>{row.delta}</span>
                </div>
                <div className="rel-metric__row">
                  <span className="rel-metric__tag">灰测</span>
                  <span className="rel-bar">
                    <span style={{ width: `${row.gray.barPct}%` }} />
                  </span>
                  <b className="rel-num">{row.gray.value}</b>
                </div>
                <div className="rel-metric__row">
                  <span className="rel-metric__tag">线上</span>
                  <span className="rel-bar rel-bar--live">
                    <span style={{ width: `${row.live.barPct}%` }} />
                  </span>
                  <b className="rel-num">{row.live.value}</b>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </section>
  );
}
