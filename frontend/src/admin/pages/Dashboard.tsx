import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";

import { api, loadUser } from "../../api";
import { Skeleton } from "../../components/ui/Skeleton";
import { serverDate } from "../../format";
import type { IntegrationSummary } from "../../integration-types";
import { levelOf } from "../page-roles";
import "./dashboard.css";

/** 看板：一屏之内按角色给「先干什么」，模块可拖动换位置，点整块进对应页。
 *  数字全部来自 /api/stats 与 /api/integrations，没有预置值；拿不到就显示破折号。 */

type RangeKey = "today" | "7d" | "30d";

const RANGES: { key: RangeKey; label: string }[] = [
  { key: "today", label: "今日" },
  { key: "7d", label: "近 7 天" },
  { key: "30d", label: "近 30 天" },
];

const ROLE_LABEL: Record<string, string> = {
  supervisor: "主管",
  agent: "客服",
  developer: "开发者",
};

// 快捷入口的图标：跟侧栏同一套线框风格，24 网格、只描边
const QUICK_ICON: Record<string, ReactNode> = {
  workbench: <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />,
  code: (
    <>
      <path d="M8.6 8.4 5 12l3.6 3.6" />
      <path d="M15.4 8.4 19 12l-3.6 3.6" />
      <path d="M13.3 5.4 10.7 18.6" />
    </>
  ),
  rocket: (
    <>
      <path d="M13.5 3.5c3.2 1 5.4 3.4 6 6.6-2.6 4.3-6.2 6.9-10.6 7.9L4.4 13c1-4.4 3.6-8 9.1-9.5z" />
      <circle cx="14.6" cy="9.4" r="1.6" />
      <path d="M6.6 15.4 4 18" />
      <path d="M9.2 18.2 7.6 20.6" />
    </>
  ),
  plug: (
    <>
      <path d="M9 3v5" />
      <path d="M15 3v5" />
      <path d="M6.5 8h11v3a5.5 5.5 0 0 1-11 0z" />
      <path d="M12 16.5V21" />
    </>
  ),
  users: (
    <>
      <circle cx="9" cy="7" r="3.7" />
      <path d="M2.6 20.4v-1.7a4.1 4.1 0 0 1 4.1-4.1h4.6a4.1 4.1 0 0 1 4.1 4.1v1.7" />
      <circle cx="17.3" cy="7.4" r="2.7" />
      <path d="M16.3 14.4a4.1 4.1 0 0 1 3.1 4.1v1.9" />
    </>
  ),
  book: (
    <>
      <path d="M2.5 3.5h5.6a3.9 3.9 0 0 1 3.9 3.9v13a3 3 0 0 0-3-3H2.5z" />
      <path d="M21.5 3.5h-5.6a3.9 3.9 0 0 0-3.9 3.9v13a3 3 0 0 1 3-3h6.5z" />
    </>
  ),
  orders: (
    <>
      <path d="M5 3.5h14v17l-2.3-1.6-2.3 1.6L12 19l-2.4 1.5-2.3-1.6L5 20.5z" />
      <path d="M8.6 8.4h6.8" />
      <path d="M8.6 12.2h6.8" />
    </>
  ),
  history: (
    <>
      <path d="M12 7.5V12l3 1.8" />
      <path d="M3.6 12a8.4 8.4 0 1 0 2.6-6" />
      <path d="M3.4 4.2v3.9h3.9" />
    </>
  ),
};

type QuickItem = { label: string; to: string; icon: keyof typeof QUICK_ICON | string; note: string };

/** 快捷入口：四个方块卡，铺满整行，图标+标题+一句说明 */
function QuickLinks({ items }: { items: QuickItem[] }) {
  const navigate = useNavigate();
  return (
    <div className="dash-links">
      {items.map((item) => (
        <button
          key={item.to}
          type="button"
          className="dash-link"
          onClick={(event) => {
            event.stopPropagation();
            navigate(item.to);
          }}
        >
          <span className="dash-link__icon">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {QUICK_ICON[item.icon]}
            </svg>
          </span>
          <span className="dash-link__go" aria-hidden="true">
            ↗
          </span>
          <span className="dash-link__title">{item.label}</span>
          <span className="dash-link__note">{item.note}</span>
        </button>
      ))}
    </div>
  );
}

type CardSpec = {
  id: string;
  title: string;
  to: string;
  /** 12 栅格里占几列、几行（行高 84） */
  span: number;
  rows: number;
  hero?: boolean;
  body: ReactNode;
};

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function show(value: unknown, suffix = ""): string {
  const n = num(value);
  if (n === null) return "—";
  return `${n.toLocaleString("zh-CN")}${suffix}`;
}

function seconds(value: unknown): string {
  const n = num(value);
  if (n === null) return "—";
  if (n < 60) return `${n} 秒`;
  if (n < 3600) {
    const minutes = Math.floor(n / 60);
    const rest = n % 60;
    return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  }
  const hours = Math.floor(n / 3600);
  if (hours < 24) {
    const minutes = Math.floor((n % 3600) / 60);
    return minutes ? `${hours} 小时 ${minutes} 分` : `${hours} 小时`;
  }
  const days = Math.floor(hours / 24);
  const restHours = hours % 24;
  return restHours ? `${days} 天 ${restHours} 小时` : `${days} 天`;
}

/** 毫秒级耗时：过千按秒说，别甩一个 37,633 毫秒 */
function ms(value: unknown): string {
  const n = num(value);
  if (n === null) return "—";
  if (n < 1000) return `${n} 毫秒`;
  return `${(n / 1000).toFixed(1)} 秒`;
}

function shortTime(iso: string | null | undefined): string {
  const date = serverDate(iso ?? null);
  if (!date) return "没跑过";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function readOrder(key: string): string[] {
  try {
    const raw = localStorage.getItem(key);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "danger" | "success" }) {
  return (
    <span className="dash-stat">
      <em>{label}</em>
      <b className={tone ? `is-${tone}` : undefined}>{value}</b>
    </span>
  );
}

function Hero({
  value,
  unit,
  note,
  tone,
  medium,
}: {
  value: string;
  unit?: string;
  note: string;
  tone?: "warn" | "danger";
  medium?: boolean;
}) {
  return (
    <div className={`dash-hero${medium ? " is-medium" : ""}${value === "—" || value === "暂无" ? " is-empty" : ""}`}>
      <strong className={tone ? `is-${tone}` : undefined}>{value}</strong>
      {unit ? <b>{unit}</b> : null}
      <em>{note}</em>
    </div>
  );
}

function Bars({ trend }: { trend: { day: string; value: number }[] }) {
  const rows = trend.slice(-14);
  const max = Math.max(1, ...rows.map((row) => row.value));
  if (!rows.length) return <p className="dash-empty">这个区间还没有会话</p>;
  // 柱子少就写全「12-01」，多了只留日，免得挤成一团
  const fullLabel = rows.length <= 8;
  return (
    <div className={`dash-bars${fullLabel ? " is-wide" : ""}`} aria-label="按天的会话量">
      {rows.map((row, index) => (
        <span key={`${row.day}-${index}`} className="dash-bar" title={`${row.day} · ${row.value} 个会话`}>
          <i style={{ height: `${Math.max(4, Math.round((row.value / max) * 100))}%` }} />
          <em>{fullLabel ? row.day : row.day.slice(3)}</em>
        </span>
      ))}
    </div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const role = loadUser()?.role ?? "agent";
  const roleLabel = ROLE_LABEL[role] ?? "成员";
  const canSeeIntegrations = levelOf(loadUser(), "integrations") !== null;

  const [range, setRange] = useState<RangeKey>("today");
  const [data, setData] = useState<any>(null);
  const [weekTrend, setWeekTrend] = useState<{ day: string; value: number }[]>([]);
  const [integration, setIntegration] = useState<IntegrationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState<Date | null>(null);
  const [editing, setEditing] = useState(false);
  const [dragging, setDragging] = useState<string | null>(null);

  const orderKey = `dashboard-order:${role}`;
  const [order, setOrder] = useState<string[]>(() => readOrder(orderKey));

  useEffect(() => setOrder(readOrder(orderKey)), [orderKey]);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const next =
        role === "supervisor"
          ? await api.statsTeam(range)
          : role === "developer"
            ? await api.statsSystem(range)
            : await api.statsMe(range);
      setData(next);
      setUpdated(new Date());
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : "统计接口没有返回");
    } finally {
      setLoading(false);
    }
  }, [range, role]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!canSeeIntegrations) return;
    let alive = true;
    api
      .integrationsSummary()
      .then((result) => {
        if (alive) setIntegration(result);
      })
      .catch(() => {
        if (alive) setIntegration(null);
      });
    return () => {
      alive = false;
    };
  }, [canSeeIntegrations]);

  // 走势卡固定看 7 天：选「今日」时只有一根柱子，看不出形状。
  useEffect(() => {
    let alive = true;
    const request =
      role === "supervisor"
        ? api.statsTeam("7d")
        : role === "developer"
          ? api.statsSystem("7d")
          : api.statsMe("7d");
    request
      .then((result) => {
        if (alive && Array.isArray(result?.trend)) setWeekTrend(result.trend);
      })
      .catch(() => {
        if (alive) setWeekTrend([]);
      });
    return () => {
      alive = false;
    };
  }, [role]);

  const cards = useMemo<CardSpec[]>(() => {
    const focus = data?.focus ?? {};
    const kpi = data?.kpi ?? {};
    const trend: { day: string; value: number }[] = Array.isArray(data?.trend) ? data.trend : [];
    const connectedCount = (integration?.channels ?? []).filter(
      (item) => item.status === "connected",
    ).length;

    if (role === "supervisor") {
      return [
        {
          id: "queue",
          title: "待人工接入",
          to: "/admin/workbench",
          span: 5,
          rows: 2,
          hero: true,
          body: (
            <>
              <Hero
                value={show(focus.queue)}
                unit="个"
                note="等待人工接入的会话"
                tone={num(focus.queue) ? "warn" : undefined}
              />
              <div className="dash-stats">
                <Stat label="超 60 秒未接入" value={show(focus.overdue, " 个")} tone={num(focus.overdue) ? "danger" : undefined} />
                <Stat label="队列最长等待" value={seconds(focus.queue_wait_sec)} />
              </div>
            </>
          ),
        },
        {
          id: "capacity",
          title: "团队产能",
          to: "/admin/workbench",
          span: 4,
          rows: 2,
          hero: true,
          body: (
            <>
              <Hero
                value={show(kpi.sessions)}
                unit="个"
                note={range === "today" ? "今日新增会话" : "本区间新增会话"}
              />
              <div className="dash-stats">
                <Stat label="AI 接待占比" value={num(kpi.sessions) ? show(kpi.ai_share, "%") : "—"} />
                <Stat label="平均首次响应" value={seconds(kpi.first_sec)} />
                <Stat label="未分配会话" value={show(kpi.unassigned, " 个")} />
              </div>
            </>
          ),
        },
        {
          id: "integration",
          title: "接口健康",
          to: "/admin/integrations",
          span: 3,
          rows: 2,
          body: (
            <>
              <Hero
                value={integration ? show(integration.today.failed) : "—"}
                unit="次"
                note="今日失败调用"
                tone={num(integration?.today.failed) ? "warn" : undefined}
              />
              <div className="dash-stats">
                <Stat label="今日调用" value={integration ? show(integration.today.total, " 次") : "—"} />
                <Stat label="已接入渠道" value={integration ? `${connectedCount}/${integration.today.channels}` : "—"} />
              </div>
            </>
          ),
        },
        {
          id: "watch",
          title: "等待最久",
          to: "/admin/observe",
          span: 5,
          rows: 3,
          body: (data?.watch ?? []).length ? (
            <>
              <ul className="dash-prio">
                {(data.watch as any[]).map((row, index) => (
                  <li key={index}>
                    <span className="dash-rank">{index + 1}</span>
                    <span className="dash-prio__body">
                      <span className="dash-prio__q">{row.preview || "未填写问题"}</span>
                      <span className="dash-prio__meta">
                        {row.owner ? `负责人 ${row.owner}` : "未分配"} · 等待 {seconds(row.wait_sec)}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
              <p className="dash-foot">
                {(() => {
                  const rows = data.watch as any[];
                  const nobody = rows.filter((row) => !row.owner).length;
                  return nobody
                    ? `近 2 天未结束会话 · 按等待时长排序 · 共 ${rows.length} 条，${nobody} 条未分配`
                    : `近 2 天未结束会话 · 按等待时长排序 · 共 ${rows.length} 条`;
                })()}
              </p>
            </>
          ) : (
            <p className="dash-empty">暂无待优先处理的会话</p>
          ),
        },
        {
          id: "agents",
          title: "坐席状态",
          to: "/admin/accounts",
          span: 4,
          rows: 3,
          body: (
            <>
              <div className="dash-stats">
                <Stat label="在线" value={show(kpi.online, " 人")} tone="success" />
                <Stat label="忙碌" value={show(kpi.busy, " 人")} />
                <Stat label="离开" value={show(kpi.away, " 人")} />
              </div>
              <div className="dash-roster">
                <div className="dash-roster__head">
                  <span>客服</span>
                  <span>在办</span>
                  <span>最长等待</span>
                </div>
                {(data?.agents ?? []).slice(0, 4).map((row: any) => (
                  <div className="dash-roster__row" key={row.id}>
                    <span className="dash-roster__name">{row.name}</span>
                    <span className="dash-roster__num">{row.open}</span>
                    <span className="dash-roster__num">{seconds(row.longest_wait)}</span>
                  </div>
                ))}
              </div>
              <p className="dash-foot">共 {(data?.agents ?? []).length} 名客服 · 查看排班</p>
            </>
          ),
        },
        {
          id: "trend",
          title: range === "today" ? "会话走势 · 近 7 天" : "会话走势",
          to: "/admin/observe",
          span: 3,
          rows: 3,
          body: <Bars trend={range === "today" ? weekTrend : trend} />,
        },
        {
          id: "links",
          title: "快捷入口",
          to: "/admin/workbench",
          span: 12,
          rows: 2,
          body: (
            <QuickLinks
              items={[
                { label: "工作台", to: "/admin/workbench", icon: "workbench", note: "名下会话与排队" },
                { label: "知识库管理", to: "/admin/knowledge-admin", icon: "book", note: "上架、草稿与解析" },
                { label: "发布管理", to: "/admin/developer/release", icon: "rocket", note: "门禁与发布记录" },
                { label: "接口", to: "/admin/integrations", icon: "plug", note: "飞书与企业微信" },
              ]}
            />
          ),
        },
      ];
    }

    if (role === "developer") {
      const evalInfo = data?.eval ?? {};
      return [
        {
          id: "volume",
          title: "系统总量",
          to: "/admin/observe",
          span: 4,
          rows: 2,
          hero: true,
          body: (
            <>
              <div className="dash-hero">
                <strong>{show(kpi.today_new, " 个")}</strong>
                <em>{range === "today" ? "今日新增会话" : "本区间新增会话"}</em>
              </div>
              <div className="dash-stats">
                <Stat label="会话总量" value={show(kpi.sessions_total)} />
                <Stat label="消息总量" value={show(kpi.messages_total)} />
              </div>
            </>
          ),
        },
        {
          id: "handoff",
          title: "转人工率",
          to: "/admin/observe",
          span: 4,
          rows: 2,
          hero: true,
          body: (
            <>
              <Hero
                value={num(kpi.today_new) ? show(focus.handoff_rate) : "—"}
                unit={num(kpi.today_new) ? "%" : undefined}
                note={num(kpi.today_new) ? "人工接手比例" : "本区间暂无新增会话"}
              />
              <div className="dash-stats">
                <Stat label="待复核" value={show(focus.pending_reviews, " 条")} />
                <Stat label="模型状态" value={kpi.model_ready ? "已就绪" : "未就绪"} tone={kpi.model_ready ? "success" : "danger"} />
              </div>
            </>
          ),
        },
        {
          id: "eval",
          title: "评测",
          to: "/admin/developer/evalset",
          span: 4,
          rows: 2,
          hero: true,
          body: (
            <>
              <div className="dash-hero is-medium">
                <strong>{num(evalInfo.rate) === null ? "—" : show(evalInfo.rate, "%")}</strong>
                <em>通过率</em>
              </div>
              <div className="dash-stats">
                <Stat label="运行记录" value={show(evalInfo.total, " 条")} />
                <Stat label="最近运行" value={shortTime(evalInfo.last_run)} />
              </div>
            </>
          ),
        },
        {
          id: "integration",
          title: "接口健康",
          to: "/admin/integrations",
          span: 4,
          rows: 2,
          hero: true,
          body: (
            <>
              <div className="dash-hero is-medium">
                <strong className={num(integration?.today.failed) ? "is-warn" : undefined}>
                  {integration ? show(integration.today.failed, " 次") : "—"}
                </strong>
                <em>今日失败调用</em>
              </div>
              <div className="dash-stats">
                <Stat label="今日调用" value={integration ? show(integration.today.total, " 次") : "—"} />
                <Stat label="已接入渠道" value={integration ? `${connectedCount}/${integration.today.channels}` : "—"} />
              </div>
            </>
          ),
        },
        {
          id: "accounts",
          title: "账号与模型",
          to: "/admin/accounts",
          span: 4,
          rows: 2,
          body: (
            <>
              <div className="dash-stats">
                <Stat label="停用账号" value={show(kpi.disabled_users, " 个")} tone={num(kpi.disabled_users) ? "danger" : undefined} />
                <Stat label="模型状态" value={kpi.model_ready ? "已就绪" : "未就绪"} tone={kpi.model_ready ? "success" : "danger"} />
              </div>
              <p className="dash-foot">平均评测耗时 {ms(evalInfo.avg_ms)}</p>
            </>
          ),
        },
        {
          id: "miss",
          title: "转人工高频问题",
          to: "/admin/developer/evalset",
          span: 4,
          rows: 2,
          body: (data?.handoff_top ?? []).length ? (
            <ul className="dash-list is-tight">
              {(data.handoff_top as any[]).slice(0, 4).map((row, index) => (
                <li key={index}>
                  <span className="dash-list__main">{row.query}</span>
                  <span className="dash-list__meta">{row.count} 次</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="dash-empty">暂无转人工高频问题</p>
          ),
        },
        {
          id: "trend",
          title: range === "today" ? "会话走势 · 近 7 天" : "会话走势",
          to: "/admin/observe",
          span: 12,
          rows: 2,
          body: <Bars trend={range === "today" ? weekTrend : trend} />,
        },
        {
          id: "links",
          title: "快捷入口",
          to: "/admin/developer/skills",
          span: 12,
          rows: 2,
          body: (
            <QuickLinks
              items={[
                { label: "开发者后台", to: "/admin/developer/skills", icon: "code", note: "Skill、切片、提示词" },
                { label: "发布管理", to: "/admin/developer/release", icon: "rocket", note: "门禁与发布记录" },
                { label: "接口", to: "/admin/integrations", icon: "plug", note: "飞书与企业微信" },
                { label: "权限管理", to: "/admin/permissions", icon: "users", note: "账号、角色、可见范围" },
              ]}
            />
          ),
        },
      ];
    }

    return [
      {
        id: "todo",
        title: "待我处理",
        to: "/admin/workbench",
        span: 6,
        rows: 2,
        hero: true,
        body: (
          <>
            <Hero
              value={show(focus.pending)}
              unit="个"
              note="名下待处理会话"
              tone={num(focus.pending) ? "warn" : undefined}
            />
            <div className="dash-stats">
              <Stat label="顾客新消息" value={show(focus.unread, " 条")} tone={num(focus.unread) ? "danger" : undefined} />
              <Stat label="我的工单" value={show(focus.tickets, " 张")} />
              <Stat label="最长等待" value={seconds(focus.wait_sec)} />
            </div>
          </>
        ),
      },
      {
        id: "response",
        title: "平均首次响应",
        to: "/admin/workbench",
        span: 3,
        rows: 2,
        body: (
          <>
            <Hero
              value={num(kpi.first_sec) === null ? "—" : seconds(kpi.first_sec)}
              note={num(kpi.first_sec) === null ? "本区间暂无回复记录" : "平均首次响应"}
              medium
            />
            <p className="dash-foot">目标 30 秒内</p>
          </>
        ),
      },
      {
        id: "volume",
        title: "我的接待量",
        to: "/admin/observe",
        span: 3,
        rows: 2,
        body: (
          <>
            <Hero
              value={show(kpi.sessions)}
              unit="个"
              note={range === "today" ? "今日接待会话" : "本区间接待会话"}
              medium
            />
            <div className="dash-stats">
              <Stat label="已结束" value={show(kpi.closed, " 个")} />
              <Stat label="AI 接待占比" value={num(kpi.sessions) ? show(kpi.ai_share, "%") : "—"} />
            </div>
          </>
        ),
      },
      {
        id: "trend",
        title: range === "today" ? "我的会话走势 · 近 7 天" : "我的会话走势",
        to: "/admin/observe",
        span: 12,
        rows: 3,
        body: <Bars trend={range === "today" ? weekTrend : trend} />,
      },
      {
        id: "links",
        title: "快捷入口",
        to: "/admin/workbench",
        span: 12,
        rows: 2,
        body: (
          <QuickLinks
            items={[
              { label: "工作台", to: "/admin/workbench", icon: "workbench", note: "接手会话、看排队" },
              { label: "订单查询", to: "/admin/orders", icon: "orders", note: "退款、改期、备注" },
              { label: "历史会话", to: "/admin/observe", icon: "history", note: "翻旧记录复盘" },
              { label: "知识库", to: "/admin/knowledge", icon: "book", note: "标准答案与词条" },
            ]}
          />
        ),
      },
    ];
  }, [data, integration, navigate, range, role, weekTrend]);

  const ordered = useMemo(() => {
    const index = new Map(order.map((id, position) => [id, position]));
    return [...cards].sort((a, b) => {
      const left = index.has(a.id) ? index.get(a.id)! : 999;
      const right = index.has(b.id) ? index.get(b.id)! : 999;
      return left === right ? 0 : left - right;
    });
  }, [cards, order]);

  const commit = (next: string[]) => {
    setOrder(next);
    localStorage.setItem(orderKey, JSON.stringify(next));
  };

  const moveCard = (from: string, to: string) => {
    const ids = ordered.map((card) => card.id);
    const fromIndex = ids.indexOf(from);
    const toIndex = ids.indexOf(to);
    if (fromIndex < 0 || toIndex < 0 || fromIndex === toIndex) return;
    ids.splice(toIndex, 0, ids.splice(fromIndex, 1)[0]);
    commit(ids);
  };

  return (
    <div className="adm-page dash-page">
      <header className="adm-page-head adm-page-head--rule dash-head">
        <div className="dash-head__text">
          <h1 className="adm-page-title">看板</h1>
          <p className="dash-sub">
            {roleLabel}视角 · {updated ? `更新于 ${updated.toLocaleTimeString("zh-CN", { hour12: false })}` : "正在取数"}
            {loading && data ? " · 刷新中" : ""}
          </p>
        </div>
        <div className="dash-tools">
          <div className="dash-seg" role="group" aria-label="统计区间">
            {RANGES.map((item) => (
              <button
                key={item.key}
                type="button"
                className={`dash-seg__btn${range === item.key ? " is-on" : ""}`}
                aria-pressed={range === item.key}
                onClick={() => setRange(item.key)}
              >
                {item.label}
              </button>
            ))}
          </div>
          {editing ? (
            <>
              <button
                type="button"
                className="dash-tool"
                onClick={() => {
                  localStorage.removeItem(orderKey);
                  setOrder([]);
                  setEditing(false);
                }}
              >
                恢复默认
              </button>
              <button type="button" className="dash-tool is-primary" onClick={() => setEditing(false)}>
                完成
              </button>
            </>
          ) : (
            <button type="button" className="dash-tool" onClick={() => setEditing(true)}>
              整理布局
            </button>
          )}
        </div>
      </header>

      {error ? (
        <div className="dash-alert" role="alert">
          取数失败：{error}
          <button type="button" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : null}

      {editing ? <p className="dash-tip">拖动任意模块换位置；换完点「完成」，下次进来还是这个顺序。</p> : null}

      <div className={`dash-grid${editing ? " is-editing" : ""}${loading && !data ? " is-loading" : ""}`}>
        {ordered.map((card) => (
          <article
            key={card.id}
            className={`dash-card${card.hero ? " is-hero" : ""}${card.rows === 1 ? " is-strip" : ""}${card.id === "links" ? " is-links" : ""}${dragging === card.id ? " is-dragging" : ""}`}
            style={{ gridColumn: `span ${card.span}`, gridRow: `span ${card.rows}` }}
            role="link"
            tabIndex={0}
            draggable={editing}
            onClick={() => {
              if (!editing) navigate(card.to);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                if (!editing) navigate(card.to);
              }
            }}
            onDragStart={() => setDragging(card.id)}
            onDragEnd={() => setDragging(null)}
            onDragOver={(event) => {
              if (editing) event.preventDefault();
            }}
            onDrop={(event) => {
              event.preventDefault();
              if (editing && dragging) moveCard(dragging, card.id);
              setDragging(null);
            }}
          >
            <div className="dash-card__head">
              <span className="dash-card__title">{card.title}</span>
              <span className="dash-card__go" aria-hidden="true">
                {editing ? "⠿" : "↗"}
              </span>
            </div>
            <div className="dash-card__body">{loading && !data ? <Skeleton h="100%" /> : card.body}</div>          </article>
        ))}
      </div>
    </div>
  );
}




