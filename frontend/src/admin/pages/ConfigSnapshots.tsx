// 配置 · LLM 节点 · 配置快照：两块分类列表——发布版本（存快照 / 回滚 / 删除）与
// 评测配置快照（保存当前配置 / 删除）。发布快照走 /api/admin/releases，
// 评测配置快照走 /api/eval/run-config/snapshots；仅主管可见。
import { Fragment, useCallback, useEffect, useState } from "react";
import { api, loadUser } from "../../api";
import type { EvalConfigNodeVars, EvalConfigSnapshot } from "../../types";
import { AdminSubtabs } from "../AdminSubnav";
import { LLM_NODES } from "../data/configmodel";
import ReleaseSnapshots from "./Release";
import "./config.css";

const errText = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

const fmtDefaultSnapshotName = () => {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  return `配置 ${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
};

export default function ConfigSnapshots() {
  const canWrite = loadUser()?.role === "supervisor";

  return (
    <div className="adm-page cfg-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">配置快照</h1>
      </div>
      <AdminSubtabs />

      {canWrite ? (
        <div className="cfg-stack">
          <ReleaseSnapshots />
          <EvalSnapshotsPanel />
        </div>
      ) : (
        <section className="cfg-panel">
          <div className="cfg-panel__body">
            <p className="cfg-node-vars">配置快照仅主管可查看和修改。</p>
          </div>
        </section>
      )}
    </div>
  );
}

/* ---------- 评测配置快照：单次测试的配置预设，保存 / 查看 / 删除 ---------- */

function EvalSnapshotsPanel() {
  const [snapshots, setSnapshots] = useState<EvalConfigSnapshot[]>([]);
  const [name, setName] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const resp = await api.getEvalRunConfigSnapshots();
      setSnapshots(resp.snapshots ?? []);
      setError("");
    } catch (err) {
      setError(errText(err, "读取评测配置快照失败"));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** 把当前生效的节点参数与提示词版本存成一份快照 */
  const saveCurrent = async () => {
    setBusy(true);
    setNote("");
    setError("");
    try {
      const configs = await api.getLlmNodeConfigs();
      const nodes: Record<string, EvalConfigNodeVars> = {};
      for (const config of configs) {
        const prompts = await api.getLlmNodePrompts(config.node_id);
        const current = prompts.prompts.find((item) => item.is_current) ?? prompts.prompts[0];
        nodes[config.node_id] = {
          model: config.model || config.global_model,
          temperature: config.temperature,
          max_tokens: config.max_tokens,
          timeout_s: config.timeout_s,
          prompt_version: prompts.current_version || "代码基线",
          prompt_body: current?.body ?? "",
        };
      }
      const resp = await api.createEvalRunConfigSnapshot({
        name: name.trim() || fmtDefaultSnapshotName(),
        nodes,
      });
      setSnapshots((prev) => [resp.snapshot, ...prev]);
      setOpenId(null);
      setName("");
      setNote(`已保存：${resp.snapshot.name}`);
    } catch (err) {
      setError(errText(err, "保存配置快照失败"));
    } finally {
      setBusy(false);
    }
  };

  const removeSnapshot = async (item: EvalConfigSnapshot) => {
    const confirmed = window.confirm(`删掉快照「${item.name}」？`);
    if (!confirmed) return;
    setBusy(true);
    setNote("");
    setError("");
    try {
      await api.deleteEvalRunConfigSnapshot(item.id);
      setSnapshots((prev) => prev.filter((row) => row.id !== item.id));
      if (openId === item.id) setOpenId(null);
      setNote(`已删掉：${item.name}`);
    } catch (err) {
      setError(errText(err, "删除配置快照失败"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="cfg-panel cfg-panel--rel rel-page" aria-label="评测配置快照">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">评测配置快照</h2>
        <span className="cfg-node-vars">单次测试的配置预设，不影响生效配置</span>
      </div>

      <div className="cfg-panel__body">
        <div className="rel-publish__foot cfg-snap-foot">
          <label className="rel-field rel-field--stack">
            <span className="rel-field__label">快照名</span>
            <input
              className="adm-input rel-field__input"
              type="text"
              value={name}
              placeholder="例如：think v6 对照"
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <button
            className="adm-btn adm-btn--sm adm-btn--primary"
            type="button"
            disabled={busy}
            onClick={() => void saveCurrent()}
          >
            {busy ? "处理中…" : "保存当前配置"}
          </button>
          {note ? <span className="rel-publish__hint">{note}</span> : null}
        </div>
        {error ? <p className="rel-error">{error}</p> : null}

        <table className="rel-table">
          <thead>
            <tr>
              <th scope="col">名称</th>
              <th scope="col">轮次</th>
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
                <td colSpan={5}>还没有评测配置快照。跑单次测试时也可以顺手存一份。</td>
              </tr>
            ) : null}
            {snapshots.map((item) => (
              <Fragment key={item.id}>
                <tr>
                  <td className="rel-mono">{item.name}</td>
                  <td className="rel-num">{item.repetitions} 轮</td>
                  <td>{item.created_by || "—"}</td>
                  <td className="rel-dim rel-num">{fmtTime(item.created_at)}</td>
                  <td className="rel-table__ops">
                    <button
                      className="rel-link"
                      type="button"
                      onClick={() => setOpenId(openId === item.id ? null : item.id)}
                    >
                      {openId === item.id ? "收起" : "详情"}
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
                {openId === item.id ? (
                  <tr>
                    <td colSpan={5}>
                      <div className="cfg-snap-detail">
                        {LLM_NODES.map((node) => {
                          const vars = item.nodes?.[node.key];
                          if (!vars) return null;
                          return (
                            <div key={node.key}>
                              <b>{node.name}</b>
                              <span>
                                {vars.model || "跟随全局"} · 温度 {vars.temperature} · 最大输出{" "}
                                {vars.max_tokens} · 超时 {vars.timeout_s}s · 提示词{" "}
                                {vars.prompt_version || "代码基线"}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
