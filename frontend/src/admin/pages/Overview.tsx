import { useMemo, useState } from "react";

import {
  AGENT_STATS,
  CUSTOMER_ISSUES,
  LEVEL_FILL,
  MODEL_RUNTIME,
  ORDER_ISSUES,
  SUMMARY_DETAILS,
  SUMMARY_METRICS,
  TODAY,
  dayStats,
  dayValues,
  daysInMonth,
  hourly,
  level,
} from "../data/core";
import "./overview.css";

const DOW = ["日", "一", "二", "三", "四", "五", "六"];

// 日历格尺寸与原型 docs/后台原型/src/pages/overview.html 一致
const CAL_W = 44;
const CAL_H = 36;
const CAL_GAP = 5;
const CAL_TOP = 18;

// 分时图坐标系：加高画布，让柱子有足够高度
const DAY_BASE = 142;
const DAY_PLOT = 114;
const DAY_X0 = 31.1;
const DAY_STEP = 23.16;
const DAY_X_LABELS: [number, string][] = [
  [37.6, "00:00"],
  [176.6, "06:00"],
  [315.6, "12:00"],
  [454.6, "18:00"],
  [570.4, "23:00"],
];

// 原型让标签承担说明、数值只保留一个数；这里全部拆成「标题 + 数值」
const MODEL_ITEMS = [
  { label: "在用模型", val: MODEL_RUNTIME.model },
  { label: "温度", val: MODEL_RUNTIME.temp },
  { label: "今日调用", val: MODEL_RUNTIME.calls },
  { label: "token 消耗", val: MODEL_RUNTIME.tokens },
  { label: "估算成本", val: MODEL_RUNTIME.cost },
  { label: "平均响应", val: MODEL_RUNTIME.response },
  { label: "P95 响应", val: MODEL_RUNTIME.p95 },
  { label: "自助解决", val: MODEL_RUNTIME.selfServe },
  { label: "工具成功", val: MODEL_RUNTIME.toolSuccess },
];

type View = { y: number; m: number; d: number };

function fmt(n: number) {
  return n.toLocaleString("en-US");
}

function pad(n: number) {
  return n < 10 ? `0${n}` : `${n}`;
}

function clampDay(y: number, m: number, d: number) {
  return Math.min(d, daysInMonth(y, m));
}

export default function Overview() {
  const [view, setView] = useState<View>({ ...TODAY });
  const [kpiPage, setKpiPage] = useState(0);

  // 指标带两页：主指标（8 项）/ 细项（9 项）
  const kpiPages = [
    SUMMARY_METRICS.map((item) => ({ label: item.label, value: item.value, unit: item.unit })),
    SUMMARY_DETAILS.map((item) => ({ label: item.label, value: item.value, unit: "" })),
  ];

  const days = useMemo(() => dayValues(view.y, view.m), [view.y, view.m]);

  const selected = dayStats(view.y, view.m, view.d);
  const hours = useMemo(() => hourly(selected.v), [selected.v]);
  const peak = Math.max(...hours);
  const peakHour = hours.indexOf(peak);
  const peakLabel = `${pad(peakHour)}:00–${peakHour === 23 ? "24:00" : `${pad(peakHour + 1)}:00`}`;

  const firstDow = new Date(view.y, view.m - 1, 1).getDay();
  // 固定 6 排：月份实际只用 4~6 排，按实际排数算高度会让卡片逐月跳一截
  const rows = 6;
  const calViewW = 7 * CAL_W + 6 * CAL_GAP;
  const calViewH = CAL_TOP + rows * CAL_H + (rows - 1) * CAL_GAP;

  const onTodayMonth = view.y === TODAY.y && view.m === TODAY.m;
  const online = AGENT_STATS.filter((agent) => agent.flag !== "离开").length;
  const mostSessions = Math.max(...AGENT_STATS.map((agent) => agent.sessions));

  const yMax = Math.max(30, Math.ceil(peak / 5) * 5);
  const gridLines: number[] = [];
  for (let g = 10; g <= yMax; g += 10) gridLines.push(g);

  const shiftMonth = (delta: number) =>
    setView((cur) => {
      let m = cur.m + delta;
      let y = cur.y;
      if (m < 1) {
        m = 12;
        y -= 1;
      } else if (m > 12) {
        m = 1;
        y += 1;
      }
      return { y, m, d: clampDay(y, m, cur.d) };
    });

  const shiftYear = (delta: number) =>
    setView((cur) => {
      const y = cur.y + delta;
      return { y, m: cur.m, d: clampDay(y, cur.m, cur.d) };
    });

  return (
    <div className="adm-page ov-page">
      <header className="adm-page-head">
        <h1 className="adm-page-title">总览</h1>
      </header>

      {/* 指标带：主指标 / 细项两页，左右箭头翻页，只占一条卡片 */}
      <section className="adm-card ov-kpis" aria-label="今日指标">
        <button
          type="button"
          className="ov-kpis__nav is-prev"
          aria-label="上一页指标"
          disabled={kpiPage === 0}
          onClick={() => setKpiPage(0)}
        >
          ‹
        </button>
        <div
          className={kpiPage === 1 ? "ov-kpis__grid is-detail" : "ov-kpis__grid"}
          style={{ gridTemplateColumns: `repeat(${kpiPages[kpiPage].length}, minmax(0, 1fr))` }}
        >
          {kpiPages[kpiPage].map((metric) => (
            <div className="ov-kpi" key={metric.label}>
              <div className="ov-kpi__label">{metric.label}</div>
              <div className="ov-kpi__val">
                {metric.value}
                {metric.unit ? <small>{metric.unit}</small> : null}
              </div>
            </div>
          ))}
        </div>
        <button
          type="button"
          className="ov-kpis__nav is-next"
          aria-label="下一页指标"
          disabled={kpiPage === kpiPages.length - 1}
          onClick={() => setKpiPage(kpiPage + 1)}
        >
          ›
        </button>
        <span className="ov-kpis__dots" aria-hidden="true">
          {kpiPages.map((page, index) => (
            <i key={page[0]?.label ?? index} className={index === kpiPage ? "is-active" : ""} />
          ))}
        </span>
      </section>

      <div className="adm-grid adm-grid--2 ov-charts">
        <section className="adm-card ov-cal">
          <div className="adm-card-head">
            <h2 className="adm-card-title">会话量 · 日历热力</h2>
            <div className="adm-card-actions">
              <div className="cal-nav" role="group" aria-label="选择月份">
                <button className="cal-nav__btn" type="button" title="上一年" aria-label="上一年" onClick={() => shiftYear(-1)}>
                  «
                </button>
                <button className="cal-nav__btn" type="button" title="上一月" aria-label="上一月" onClick={() => shiftMonth(-1)}>
                  ‹
                </button>
                <span className="cal-nav__label">
                  {view.y} 年 {view.m} 月
                </span>
                <button className="cal-nav__btn" type="button" title="下一月" aria-label="下一月" onClick={() => shiftMonth(1)}>
                  ›
                </button>
                <button className="cal-nav__btn" type="button" title="下一年" aria-label="下一年" onClick={() => shiftYear(1)}>
                  »
                </button>
              </div>
              {onTodayMonth ? null : (
                <button className="cal-nav__today" type="button" onClick={() => setView({ ...TODAY })}>
                  回到今天
                </button>
              )}
            </div>
          </div>

          <div className="ov-cal__body">
            <div className="ov-cal__main">
              <svg
                className="ov-cal__svg"
                viewBox={`0 0 ${calViewW} ${calViewH}`}
                role="img"
                aria-label={`${view.y} 年 ${view.m} 月每日会话量，选中 ${view.m} 月 ${view.d} 日 ${fmt(selected.v)} 通`}
              >
                {DOW.map((weekday, i) => (
                  <text
                    key={weekday}
                    className="ov-cal__dow"
                    x={i * (CAL_W + CAL_GAP) + CAL_W / 2}
                    y={11}
                    textAnchor="middle"
                  >
                    {weekday}
                  </text>
                ))}
                {days.map((value, idx) => {
                  const day = idx + 1;
                  const pos = firstDow + idx;
                  const x = (pos % 7) * (CAL_W + CAL_GAP);
                  const y = CAL_TOP + Math.floor(pos / 7) * (CAL_H + CAL_GAP);
                  const lv = level(value);
                  const deep = lv === 4;
                  const isToday = view.y === TODAY.y && view.m === TODAY.m && day === TODAY.d;
                  const classes = ["ov-cal__cellg", isToday ? "is-today" : "", day === view.d ? "is-sel" : ""]
                    .filter(Boolean)
                    .join(" ");
                  return (
                    <g key={day} className={classes} onClick={() => setView((cur) => ({ ...cur, d: day }))}>
                      <rect x={x} y={y} width={CAL_W} height={CAL_H} rx={7} fill={LEVEL_FILL[lv]}>
                        <title>{`${view.m} 月 ${day} 日 · ${fmt(value)} 通${isToday ? " · 今天" : ""}`}</title>
                      </rect>
                      <text
                        className={deep ? "ov-cal__date is-deep" : "ov-cal__date"}
                        x={x + CAL_W / 2}
                        y={y + 22}
                        textAnchor="middle"
                      >
                        {day}
                      </text>
                      <text
                        className={deep ? "ov-cal__count is-deep" : "ov-cal__count"}
                        x={x + CAL_W / 2}
                        y={y + 22}
                        textAnchor="middle"
                      >
                        {value}
                      </text>
                    </g>
                  );
                })}
              </svg>

              <div className="ov-cal__legend">
                <span className="ov-scale__text">少</span>
                <span className="ov-scale">
                  {LEVEL_FILL.map((fill) => (
                    <span key={fill} className="ov-lv" style={{ background: fill }} />
                  ))}
                </span>
                <span className="ov-scale__text">多</span>
                <span className="ov-cal__legend-note">颜色越深，会话越多 · 单位：通</span>
              </div>
            </div>
          </div>
        </section>

        <section className="adm-card ov-day">
          <div className="adm-card-head">
            <h2 className="adm-card-title">分时分布</h2>
          </div>

          <div className="ov-day__body">
            <div className="ov-day__chart">
              <svg
                viewBox="0 0 600 168"
                role="img"
                aria-label={`${view.m} 月 ${view.d} 日每小时会话量，峰值 ${peakLabel} ${peak} 通`}
              >
                <defs>
                  <linearGradient id="ovDayGrad" x1="0" y1="1" x2="0" y2="0">
                    <stop offset="0" stopColor={LEVEL_FILL[0]} />
                    <stop offset="1" stopColor={LEVEL_FILL[3]} />
                  </linearGradient>
                </defs>
                {gridLines.map((g) => {
                  const y = DAY_BASE - (DAY_PLOT * g) / yMax;
                  return (
                    <g key={g}>
                      <line className="ov-day__grid" x1={26} y1={y} x2={582} y2={y} />
                      <text className="ov-day__axis-text" x={22} y={y + 3} textAnchor="end">
                        {g}
                      </text>
                    </g>
                  );
                })}
                <text className="ov-day__axis-text" x={26} y={12}>
                  通
                </text>
                <line className="ov-day__base" x1={26} y1={DAY_BASE} x2={582} y2={DAY_BASE} />
                {hours.map((value, hour) => {
                  const h = (DAY_PLOT * value) / yMax;
                  return (
                    <rect
                      key={hour}
                      className={hour === peakHour ? "ov-day__bar is-peak" : "ov-day__bar"}
                      x={DAY_X0 + hour * DAY_STEP}
                      y={DAY_BASE - h}
                      width={13}
                      height={h}
                      rx={3}
                      fill={hour === peakHour ? LEVEL_FILL[4] : "url(#ovDayGrad)"}
                    >
                      <title>{`${pad(hour)}:00 · ${value} 通`}</title>
                    </rect>
                  );
                })}
                {DAY_X_LABELS.map(([x, label]) => (
                  <text key={label} className="ov-day__x-label" x={x} y={160} textAnchor="middle">
                    {label}
                  </text>
                ))}
                <text className="ov-day__peak" x={582} y={12} textAnchor="end">
                  峰值 {peakLabel} · {peak} 通
                </text>
              </svg>
            </div>

            <div className="ov-day__side">
              <div className="ov-day__stat">
                <span>当日会话</span>
                <b>{fmt(selected.v)} 通</b>
              </div>
              <div>
                <span>峰值时段</span>
                <b>{peakLabel}</b>
                <span className="ov-day__peak-val">{peak} 通</span>
              </div>
              <div>
                <span>每小时均值</span>
                <b>{Math.round(selected.v / 24)} 通</b>
              </div>
              <div>
                <span>AI 处理占比</span>
                <b>{selected.ai}%</b>
              </div>
            </div>
          </div>
        </section>
      </div>

      <div className="adm-grid adm-grid--3 ov-mini-row">
        <section className="adm-card ov-mini">
          <div className="adm-card-head">
            <h2 className="adm-card-title">客服工作情况</h2>
            <span className="adm-card-hint">
              在线 {online} / {AGENT_STATS.length} · 待接管 1 · 排队 2
            </span>
          </div>
          <div className="ov-team">
            {AGENT_STATS.map((agent) => (
              <div className="ov-agent" key={agent.name}>
                <span className="ov-agent__name">{agent.name}</span>
                <span className="adm-bar ov-agent__bar">
                  <span style={{ width: `${(agent.sessions / mostSessions) * 100}%` }} />
                </span>
                <span className="ov-agent__num">{agent.sessions}</span>
                {agent.flag ? (
                  <span className={agent.flag === "离开" ? "ov-agent__flag is-muted" : "ov-agent__flag"}>
                    {agent.flag}
                  </span>
                ) : (
                  <span className="ov-agent__resp">{agent.first}</span>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="adm-card ov-mini">
          <div className="adm-card-head">
            <h2 className="adm-card-title">客服问题</h2>
            <span className="adm-card-hint">今日 {CUSTOMER_ISSUES.total} 通</span>
          </div>
          <div className="ov-issues__cols">
            {CUSTOMER_ISSUES.groups.map((group) => {
              const most = Math.max(...group.items.map((item) => item.count));
              return (
                <div className="ov-issue-group" key={group.name}>
                  <div className="ov-issue-group__head">
                    <span>{group.name}</span>
                    <b>{group.total} 通</b>
                  </div>
                  {group.items.map((item) => (
                    <div className="ov-issue-row" key={item.name}>
                      <span className="ov-issue-row__name">{item.name}</span>
                      <div className="adm-bar ov-issue-row__bar">
                        <span style={{ width: `${Math.round((item.count / most) * 100)}%` }} />
                      </div>
                      <span className="ov-issue-row__num">{item.count} 通</span>
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        </section>

        <section className="adm-card ov-mini">
          <div className="adm-card-head">
            <h2 className="adm-card-title">订单问题</h2>
            <span className="adm-card-hint">
              今日 {ORDER_ISSUES.total} 通 · 占 {ORDER_ISSUES.share}
            </span>
          </div>
          <div className="ov-issue-group">
            {ORDER_ISSUES.items.map((item) => (
              <div className="ov-issue-row" key={item.name}>
                <span className="ov-issue-row__name">{item.name}</span>
                <div className="adm-bar ov-issue-row__bar">
                  <span
                    style={{
                      width: `${Math.round((item.count / Math.max(...ORDER_ISSUES.items.map((row) => row.count))) * 100)}%`,
                    }}
                  />
                </div>
                <span className="ov-issue-row__num">{item.count} 通</span>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="adm-card ov-model">
        <div className="adm-card-head">
          <h2 className="adm-card-title">模型运行</h2>
          <span className="adm-card-hint">今日 · 示例数字</span>
        </div>
        <div className="ov-model__row">
          {MODEL_ITEMS.map((item) => (
            <div className="ov-model__item" key={item.label}>
              <span className="ov-model__label">{item.label}</span>
              <b className="ov-model__val">{item.val}</b>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
