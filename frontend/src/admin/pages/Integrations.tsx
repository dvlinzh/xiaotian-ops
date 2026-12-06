import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api, loadUser } from "../../api";
import { SkeletonForm, SkeletonTable } from "../../components/ui/Skeleton";
import { markInboxSeen } from "../../inbox";
import { serverDate } from "../../format";
import type {
  IntegrationChannel,
  IntegrationConfig,
  IntegrationKey,
  IntegrationLog,
  IntegrationSummary,
} from "../../integration-types";
import Drawer from "../components/Drawer";
import { levelOf } from "../page-roles";
import "./integrations.css";

/** 接口：总览 + 飞书 + 企业微信客服。
 *  数字来自 /api/integrations，配置抽屉只改凭证与回调，不发外网请求。 */

const TITLES: Record<IntegrationKey, string> = { feishu: "飞书", wecom: "企业微信" };

const OUTCOME_LABEL: Record<string, string> = {
  success: "成功",
  failed: "失败",
  ignored: "已忽略",
};

function hhmmss(iso: string): string {
  const date = serverDate(iso);
  if (!date) return "—";
  return date.toLocaleTimeString("zh-CN", { hour12: false });
}

function stamp(iso: string | null | undefined): string {
  const date = serverDate(iso ?? null);
  if (!date) return "没记录";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function copyText(text: string) {
  if (navigator.clipboard?.writeText) {
    void navigator.clipboard.writeText(text).catch(() => undefined);
    return;
  }
  const area = document.createElement("textarea");
  area.value = text;
  document.body.appendChild(area);
  area.select();
  document.execCommand("copy");
  document.body.removeChild(area);
}

function Field({
  label,
  value,
  secret,
  editable,
  onChange,
  placeholder,
  hint,
}: {
  label: string;
  value: string;
  secret?: boolean;
  editable: boolean;
  onChange: (next: string) => void;
  placeholder?: string;
  hint?: string;
}) {
  const [reveal, setReveal] = useState(false);
  return (
    <label className="intg-field">
      <span className="intg-field__label">{label}</span>
      <span className="intg-field__control">
        <input
          type={secret && !reveal ? "password" : "text"}
          value={value}
          readOnly={!editable}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
        {secret ? (
          <button type="button" className="intg-mini" onClick={() => setReveal((open) => !open)}>
            {reveal ? "隐藏" : "显示"}
          </button>
        ) : null}
        <button type="button" className="intg-mini" onClick={() => copyText(value)} disabled={!value}>
          复制
        </button>
      </span>
      {hint ? <em className="intg-field__hint">{hint}</em> : null}
    </label>
  );
}

function Toggle({
  label,
  checked,
  editable,
  onChange,
  hint,
}: {
  label: string;
  checked: boolean;
  editable: boolean;
  onChange: (next: boolean) => void;
  hint?: string;
}) {
  return (
    <div className="intg-toggle">
      <div className="intg-toggle__text">
        <span>{label}</span>
        {hint ? <em>{hint}</em> : null}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        className={`intg-switch${checked ? " is-on" : ""}`}
        disabled={!editable}
        onClick={() => onChange(!checked)}
      >
        <i />
      </button>
    </div>
  );
}

export default function Integrations() {
  // 进过接口页就算看过：断连与发送失败的数字随之清掉
  useEffect(() => {
    void markInboxSeen("integration");
  }, []);

  const location = useLocation();
  const navigate = useNavigate();
  const canEdit = levelOf(loadUser(), "integrations") === "edit";

  const channel: IntegrationKey | null = location.pathname.endsWith("/feishu")
    ? "feishu"
    : location.pathname.endsWith("/wecom")
      ? "wecom"
      : null;

  const [summary, setSummary] = useState<IntegrationSummary | null>(null);
  const [detail, setDetail] = useState<IntegrationChannel | null>(null);
  const [logs, setLogs] = useState<IntegrationLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [drawer, setDrawer] = useState(false);
  const [draft, setDraft] = useState<IntegrationConfig>({});
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [overview, trail] = await Promise.all([
        api.integrationsSummary(),
        api.integrationLogs(channel ?? undefined, channel ? 30 : 40),
      ]);
      setSummary(overview);
      setLogs(trail.items);
      if (channel) {
        const one = await api.integrationDetail(channel);
        setDetail(one);
      } else {
        setDetail(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "接口数据没有取到");
    } finally {
      setLoading(false);
    }
  }, [channel]);

  useEffect(() => {
    setDrawer(false);
    setNotice(null);
    void load();
  }, [load]);

  const channels = summary?.channels ?? [];
  const current = channel ? detail ?? channels.find((item) => item.key === channel) ?? null : null;
  const connected = channels.filter((item) => item.status === "connected").length;

  const openConfig = (target: IntegrationChannel) => {
    setDraft({ ...target.config });
    setNotice(null);
    setDrawer(true);
  };

  const patch = (key: keyof IntegrationConfig, value: unknown) =>
    setDraft((prev) => ({ ...prev, [key]: value }));

  const save = async () => {
    if (!current || saving) return;
    setSaving(true);
    setNotice(null);
    try {
      const next = await api.saveIntegration(current.key, draft);
      setDetail(next);
      setSummary((prev) =>
        prev
          ? { ...prev, channels: prev.channels.map((item) => (item.key === next.key ? next : item)) }
          : prev,
      );
      setNotice({ ok: true, text: "已保存。凭证不全会自动退回未接入。" });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSaving(false);
    }
  };

  const runTest = async () => {
    if (!current || testing) return;
    setTesting(true);
    setNotice(null);
    try {
      const result = await api.testIntegration(current.key);
      setNotice({
        ok: result.ok,
        text: result.ok ? `${result.note}。字段齐全。` : `${result.note}。${result.problems.join("；")}`,
      });
      await load();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "检查失败" });
    } finally {
      setTesting(false);
    }
  };

  const title = channel ? TITLES[channel] : "接口总览";
  const sub = useMemo(() => {
    if (!summary) return "正在读取调用情况";
    if (channel && current) {
      return `${current.status === "connected" ? "已接入" : "未接入"} · 今日调用 ${current.today.total} 次 · 失败 ${current.today.failed} 次`;
    }
    return `今日调用 ${summary.today.total} 次 · 失败 ${summary.today.failed} 次 · ${connected}/${summary.today.channels} 个渠道已接入`;
  }, [channel, connected, current, summary]);

  const savedAccounts = current?.config.kf_accounts ?? [];
  const draftAccounts = draft.kf_accounts ?? [];

  return (
    <div className="adm-page intg-page">
      <header className="adm-page-head adm-page-head--rule intg-head">
        <div>
          <h1 className="adm-page-title">{title}</h1>
          <p className="intg-sub">{sub}</p>
        </div>
        <div className="intg-actions">
          {current ? (
            <>
              <button
                type="button"
                className="adm-btn"
                disabled={!canEdit || testing}
                title={canEdit ? undefined : "只有有编辑权限的人能跑检查"}
                onClick={() => void runTest()}
              >
                {testing ? "检查中…" : "检查凭证"}
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                disabled={!canEdit}
                title={canEdit ? undefined : "只有有编辑权限的人能改凭证"}
                onClick={() => openConfig(current)}
              >
                配置
              </button>
            </>
          ) : null}
        </div>
      </header>

      {error ? (
        <div className="intg-alert" role="alert">
          取数失败：{error}
          <button type="button" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : null}

      {!channel ? (
        <>
          <div className="intg-tiles">
            {channels.map((item) => (
              <button
                key={item.key}
                type="button"
                className="adm-card intg-tile"
                onClick={() => navigate(`/admin/integrations/${item.key}`)}
              >
                <span className="intg-tile__top">
                  <span className="intg-tile__name">{item.name}</span>
                  <span className={`intg-status is-${item.status === "connected" ? "ok" : "off"}`}>
                    <i />
                    {item.status === "connected" ? "已接入" : "未接入"}
                  </span>
                </span>
                <span className="intg-tile__num">{item.today.total}</span>
                <span className="intg-tile__meta">
                  今日调用 · 失败 {item.today.failed} 次
                  {item.missing.length ? ` · 缺 ${item.missing.length} 项` : ""}
                </span>
                <span className="intg-tile__foot">
                  最近检查 {item.last_test.at ? hhmmss(item.last_test.at) : "没检查过"} · 修改人 {item.updated_by || "—"}
                </span>
              </button>
            ))}
            {!channels.length && !loading ? <p className="intg-empty">还没有配置任何渠道。</p> : null}
          </div>

          <section className="adm-card intg-panel">
            <div className="intg-panel__head">
              <h2>全部调用</h2>
              <span>入站回调与出站调用分开记，失败原样留痕</span>
            </div>
            <LogTable rows={logs} showChannel loading={loading} />
          </section>
        </>
      ) : (
        <>
          <div className="intg-cols">
            <section className="adm-card intg-panel intg-config">
              <div className="intg-panel__head">
                <h2>连接配置</h2>
                <span>{current?.status === "connected" ? "凭证齐全" : "还缺字段"}</span>
              </div>
              {current ? (
                <div className="intg-rows">
                  {channel === "feishu" ? (
                    <>
                      <Row label="App ID" value={String(current.config.app_id ?? "")} />
                      <Row label="App Secret" value={String(current.config.app_secret ?? "")} secret />
                      <Row label="Verification Token" value={String(current.config.verification_token ?? "")} secret />
                      <Row label="Encrypt Key" value={String(current.config.encrypt_key ?? "")} secret />
                      <Row label="接收地址" value={String(current.config.receive_url ?? "")} copy />
                    </>
                  ) : (
                    <>
                      <Row label="企业 ID" value={String(current.config.corp_id ?? "")} />
                      <Row label="客服 Secret" value={String(current.config.secret ?? "")} secret />
                      <Row label="回调 Token" value={String(current.config.callback_token ?? "")} secret />
                      <Row label="EncodingAESKey" value={String(current.config.encoding_aes_key ?? "")} secret />
                      <Row label="接收地址" value={String(current.config.receive_url ?? "")} copy />
                      <Row
                        label="会话消息管理"
                        value={current.config.session_manage ? "已开启" : "未开启"}
                        hint="不开这一项，转人工接口调不通"
                      />
                    </>
                  )}
                  {current.missing.length ? (
                    <p className="intg-missing">缺：{current.missing.join("、")}</p>
                  ) : null}
                </div>
              ) : loading ? (
                <SkeletonForm rows={5} label="正在读取渠道配置" />
              ) : (
                <p className="intg-empty">没有这个渠道</p>
              )}
              {current ? (
                <p className="intg-meta">
                  最后修改 {current.updated_by || "系统"} · {stamp(current.updated_at)}
                </p>
              ) : null}
            </section>

            <div className="intg-side">
              <section className="adm-card intg-panel">
                <div className="intg-panel__head">
                  <h2>今天</h2>
                </div>
                <div className="intg-kpis">
                  <span>
                    <em>调用</em>
                    <b>{current?.today.total ?? 0}</b>
                  </span>
                  <span>
                    <em>失败</em>
                    <b className={(current?.today.failed ?? 0) > 0 ? "is-danger" : undefined}>
                      {current?.today.failed ?? 0}
                    </b>
                  </span>
                  <span>
                    <em>忽略</em>
                    <b>{current?.today.ignored ?? 0}</b>
                  </span>
                </div>
                <p className="intg-note">
                  最近检查：
                  {current?.last_test.at ? hhmmss(current.last_test.at) : "没检查过"}
                  {current?.last_test.ok ? " · 字段齐全" : " · 未通过"}
                </p>
              </section>

              {channel === "wecom" ? (
                <section className="adm-card intg-panel">
                  <div className="intg-panel__head">
                    <h2>客服账号</h2>
                    <span>按 open_kfid 分别记游标</span>
                  </div>
                  {savedAccounts.length ? (
                    <ul className="intg-accounts">
                      {savedAccounts.map((item) => (
                        <li key={item.open_kfid}>
                          <span>{item.name}</span>
                          <code>{item.open_kfid}</code>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="intg-empty">还没填客服账号，回调收不到消息。</p>
                  )}
                </section>
              ) : (
                <section className="adm-card intg-panel">
                  <div className="intg-panel__head">
                    <h2>事件订阅</h2>
                  </div>
                  <ul className="intg-events">
                    {[
                      ["message", "消息事件", "顾客发来的消息与卡片回调"],
                      ["ticket", "工单事件", "工单创建、认领、关闭"],
                      ["bot_join", "机器人入群", "被拉进群时同步会话"],
                    ].map(([key, label, hint]) => {
                      const on = Boolean(current?.config.events?.[key]);
                      return (
                        <li key={key}>
                          <span>
                            <b>{label}</b>
                            <em>{hint}</em>
                          </span>
                          <i className={`intg-dot${on ? " is-on" : ""}`}>{on ? "已订阅" : "未订阅"}</i>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              )}
            </div>
          </div>

          <section className="adm-card intg-panel intg-guide">
            <div className="intg-panel__head">
              <h2>接入说明</h2>
              <span>踩过的坑，先写在这里，免得下次再对一遍文档</span>
            </div>
            <ul>
              {(channel === "feishu"
                ? [
                    "接收地址要公网 HTTPS 可达，飞书会先发一次校验请求",
                    "Verification Token（校验令牌）与 Encrypt Key（加密密钥）要和开放平台后台一致",
                    "凭证不全时保存会自动退回未接入，不会显示假的已连接",
                  ]
                : [
                    "回调只负责通知，消息本身要靠 sync_msg（拉取消息接口）带游标拉取",
                    "游标 next_cursor（下次拉取的起点）按 open_kfid（客服账号）分开存，不传游标会触发限频",
                    "开启 API 后企业微信客户端不再收消息，48 小时内最多回 5 条",
                  ]
              ).map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </section>

          <section className="adm-card intg-panel">
            <div className="intg-panel__head">
              <h2>调用日志</h2>
              <span>{channel === "wecom" ? "回调触发拉取，不轮询" : "事件推送与主动发消息"}</span>
            </div>
            <LogTable rows={logs} loading={loading} />
          </section>
        </>
      )}

      {drawer && current ? (
        <Drawer
          onClose={() => setDrawer(false)}
          title={`${current.name}配置`}
          sub={<p>改完点「保存」；「检查凭证」只校验字段，不请求对方服务器。</p>}
          footer={
            <>
              <button
                type="button"
                className="adm-btn"
                onClick={() => void runTest()}
                disabled={!canEdit || testing}
              >
                {testing ? "检查中…" : "检查凭证"}
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                onClick={() => void save()}
                disabled={!canEdit || saving}
              >
                {saving ? "保存中…" : "保存"}
              </button>
            </>
          }
        >
          <section className="intg-block">
            <h3>凭证</h3>
            {current.key === "feishu" ? (
              <>
                <Field
                  label="App ID"
                  value={String(draft.app_id ?? "")}
                  editable={canEdit}
                  onChange={(next) => patch("app_id", next)}
                  placeholder="cli_ 开头"
                />
                <Field
                  label="App Secret"
                  value={String(draft.app_secret ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("app_secret", next)}
                />
                <Field
                  label="Verification Token"
                  value={String(draft.verification_token ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("verification_token", next)}
                />
                <Field
                  label="Encrypt Key"
                  value={String(draft.encrypt_key ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("encrypt_key", next)}
                  hint="开了加密推送才要填"
                />
              </>
            ) : (
              <>
                <Field
                  label="企业 ID"
                  value={String(draft.corp_id ?? "")}
                  editable={canEdit}
                  onChange={(next) => patch("corp_id", next)}
                  placeholder="ww 开头"
                />
                <Field
                  label="客服 Secret"
                  value={String(draft.secret ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("secret", next)}
                  hint="企业微信客服的 Secret（密钥）在「开发配置」里，不是自建应用的 Secret"
                />
                <Field
                  label="回调 Token"
                  value={String(draft.callback_token ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("callback_token", next)}
                />
                <Field
                  label="EncodingAESKey"
                  value={String(draft.encoding_aes_key ?? "")}
                  secret
                  editable={canEdit}
                  onChange={(next) => patch("encoding_aes_key", next)}
                  hint="43 位"
                />
              </>
            )}
          </section>

          <section className="intg-block">
            <h3>回调</h3>
            <Field
              label="接收地址"
              value={String(draft.receive_url ?? "")}
              editable={canEdit}
              onChange={(next) => patch("receive_url", next)}
              placeholder="https://"
              hint={
                current.key === "feishu"
                  ? "填到飞书开放平台的事件订阅里"
                  : "填到微信客服的接收事件服务器里"
              }
            />
          </section>

          {current.key === "wecom" ? (
            <section className="intg-block">
              <h3>客服账号</h3>
              {draftAccounts.map((item, index) => (
                <div className="intg-account" key={index}>
                  <input
                    value={item.name}
                    readOnly={!canEdit}
                    placeholder="备注名"
                    onChange={(event) => {
                      const next = [...draftAccounts];
                      next[index] = { ...item, name: event.target.value };
                      patch("kf_accounts", next);
                    }}
                  />
                  <input
                    value={item.open_kfid}
                    readOnly={!canEdit}
                    placeholder="open_kfid"
                    onChange={(event) => {
                      const next = [...draftAccounts];
                      next[index] = { ...item, open_kfid: event.target.value };
                      patch("kf_accounts", next);
                    }}
                  />
                  {canEdit ? (
                    <button
                      type="button"
                      className="intg-mini"
                      onClick={() => patch("kf_accounts", draftAccounts.filter((_, i) => i !== index))}
                    >
                      删除
                    </button>
                  ) : null}
                </div>
              ))}
              {canEdit ? (
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  onClick={() => patch("kf_accounts", [...draftAccounts, { name: "", open_kfid: "" }])}
                >
                  添加账号
                </button>
              ) : null}
              <Toggle
                label="会话消息管理"
                hint="转人工之前必须先开；开了以后企业微信客户端不再收消息"
                checked={Boolean(draft.session_manage)}
                editable={canEdit}
                onChange={(next) => patch("session_manage", next)}
              />
            </section>
          ) : (
            <section className="intg-block">
              <h3>事件订阅</h3>
              {[
                ["message", "消息事件"],
                ["ticket", "工单事件"],
                ["bot_join", "机器人入群"],
              ].map(([key, label]) => (
                <Toggle
                  key={key}
                  label={label}
                  checked={Boolean(draft.events?.[key])}
                  editable={canEdit}
                  onChange={(next) => patch("events", { ...(draft.events ?? {}), [key]: next })}
                />
              ))}
            </section>
          )}

          {notice ? (
            <p className={`intg-notice${notice.ok ? " is-ok" : " is-bad"}`} role="status">
              {notice.text}
            </p>
          ) : null}
        </Drawer>
      ) : null}
    </div>
  );
}

function Row({
  label,
  value,
  secret,
  copy,
  hint,
}: {
  label: string;
  value: string;
  secret?: boolean;
  copy?: boolean;
  hint?: string;
}) {
  const [reveal, setReveal] = useState(false);
  const shown = secret && !reveal ? value.replace(/[^•]/g, "•") : value || "—";
  return (
    <div className="intg-row">
      <span className="intg-row__label">{label}</span>
      <span className="intg-row__value">{shown}</span>
      <span className="intg-row__ops">
        {secret ? (
          <button type="button" className="intg-mini" onClick={() => setReveal((open) => !open)}>
            {reveal ? "隐藏" : "查看"}
          </button>
        ) : null}
        {copy ? (
          <button type="button" className="intg-mini" onClick={() => copyText(value)} disabled={!value}>
            复制
          </button>
        ) : null}
      </span>
      {hint ? <em className="intg-row__hint">{hint}</em> : null}
    </div>
  );
}

function LogTable({
  rows,
  showChannel,
  loading,
}: {
  rows: IntegrationLog[];
  showChannel?: boolean;
  loading?: boolean;
}) {
  if (loading && !rows.length) return <SkeletonTable rows={6} cols={showChannel ? 7 : 6} />;
  if (!rows.length) return <p className="intg-empty">这段还没有调用记录。</p>;
  return (
    <div className="intg-tablewrap">
      <table className="intg-table">
        <thead>
          <tr>
            <th>时间</th>
            {showChannel ? <th>渠道</th> : null}
            <th>方向</th>
            <th>接口</th>
            <th>触发</th>
            <th>结果</th>
            <th className="is-num">耗时</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td className="is-time">{hhmmss(row.at)}</td>
              {showChannel ? <td>{TITLES[row.channel]}</td> : null}
              <td>{row.direction === "in" ? "入站" : "出站"}</td>
              <td className="is-mono">{row.endpoint}</td>
              <td>{row.trigger}</td>
              <td>
                <span className={`intg-outcome is-${row.outcome}`}>{OUTCOME_LABEL[row.outcome] ?? row.outcome}</span>
              </td>
              <td className="is-num">{row.cost_ms} 毫秒</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
