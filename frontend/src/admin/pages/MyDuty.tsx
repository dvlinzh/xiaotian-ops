import { useEffect, useMemo, useState } from "react";

import { loadUser } from "../../api";
import { markInboxSeen } from "../../inbox";
import { markDutySeen } from "../data/duty-notice";
import {
  SHIFT_META,
  STAFF,
  addDays,
  buildMonth,
  isWeekend,
  monthDates,
  parseISO,
  shiftMonth,
  todayISO,
  weekdayIndexOf,
} from "../data/shift";
import type { MonthPlan, ShiftCode } from "../data/shift";
import Drawer from "../components/Drawer";
import "./my-duty.css";

type Req = {
  id: string;
  kind: "month" | "day";
  title: string;
  sub: string;
  state: "wait" | "done";
};

const WEEK_LABEL = ["一", "二", "三", "四", "五", "六", "日"];
const CODES: ShiftCode[] = ["morning", "evening", "rest"];

const planCache = new Map<string, MonthPlan>();
function planOf(year: number, month: number): MonthPlan {
  const key = `${year}-${month}`;
  const hit = planCache.get(key);
  if (hit) return hit;
  const plan = buildMonth(year, month);
  planCache.set(key, plan);
  return plan;
}

function monthOf(iso: string): { year: number; month: number } {
  const [year, month] = iso.split("-").map(Number);
  return { year, month };
}

function shortDate(iso: string): string {
  const [, month, day] = iso.split("-").map(Number);
  return `${month} 月 ${day} 日`;
}

function gapInDays(from: string, to: string): number {
  return Math.round((parseISO(to).getTime() - parseISO(from).getTime()) / 86400000);
}

function longestRun(days: string[]): number {
  const set = new Set(days);
  let best = 0;
  days.forEach((day) => {
    if (!set.has(addDays(day, -1))) {
      let length = 0;
      let cursor = day;
      while (set.has(cursor)) {
        length += 1;
        cursor = addDays(cursor, 1);
      }
      if (length > best) best = length;
    }
  });
  return best;
}

/** 每月 25 日主管发布下月排班；发布之前随便改，发布之后要改直接找主管。 */
function selectionState(now: Date) {
  const day = now.getDate();
  const next = shiftMonth(now.getFullYear(), now.getMonth() + 1, 1);
  const published = day >= 25;
  return {
    next,
    open: !published,
    published,
    publishAt: `${now.getMonth() + 1} 月 25 日`,
  };
}

type DutyMonthProps = {
  year: number;
  month: number;
  cells: Record<string, ShiftCode>;
  meId: string;
  today: string;
  emptyHint?: boolean;
  onOpenDay?: (iso: string) => void;
};

function DutyMonth({ year, month, cells, meId, today, emptyHint, onOpenDay }: DutyMonthProps) {
  const blanks = weekdayIndexOf(`${year}-${String(month).padStart(2, "0")}-01`);
  const dates = monthDates(year, month);

  return (
    <div className="duty-cal">
      {WEEK_LABEL.map((label) => (
        <div className="duty-cal__wk" key={label}>
          {label}
        </div>
      ))}

      {Array.from({ length: blanks }, (_, index) => (
        <div className="duty-day is-blank" key={`blank-${index}`} />
      ))}

      {dates.map((iso) => {
        const code = cells[iso] ?? null;
        const isToday = iso === today;
        const classes = ["duty-day"];
        if (isToday) classes.push("is-today");
        if (code && emptyHint) classes.push("has-wish");
        if (code === "rest") classes.push("is-rest");
        if (isWeekend(iso)) classes.push("is-wkend");
        if (onOpenDay) classes.push("is-clickable");

        return (
          <button
            type="button"
            key={iso}
            className={classes.join(" ")}
            onClick={() => onOpenDay?.(iso)}
            disabled={!onOpenDay}
          >
            <span className="duty-day__n">{parseISO(iso).getDate()}</span>
            {isToday ? <span className="duty-day__tag">今天</span> : null}
            {code === "morning" ? (
              <span className="duty-day__s">
                <i className="duty-dot is-m" />
                早班
              </span>
            ) : null}
            {code === "evening" ? (
              <span className="duty-day__s">
                <i className="duty-dot is-e" />
                晚班
              </span>
            ) : null}
            {code === "rest" ? <span className="duty-day__s">休息</span> : null}
            {!code && emptyHint ? (
              <span className="duty-day__s is-muted">未标</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export default function MyDuty() {
  // 进过这一页就算「值班通知看过了」
  useEffect(() => {
    void markInboxSeen("duty");
  }, []);

  const me = loadUser();
  const matched = STAFF.find((item) => item.name === me?.name);
  const staff = matched ?? STAFF[0];
  const staffId = staff.id;

  const today = todayISO();
  const thisMonth = monthOf(today);
  const [cursor, setCursor] = useState(thisMonth);
  const [wishes, setWishes] = useState<Record<string, ShiftCode>>({});
  const [submitted, setSubmitted] = useState<{ month: number; days: string[] } | null>(null);
  const [drawer, setDrawer] = useState<string | null>(null);
  const [pending, setPending] = useState<ShiftCode | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reqs, setReqs] = useState<Req[]>([
    { id: "r1", kind: "day", title: "12 月 26 日 · 想休息", sub: "12 月 19 日提交 · 想和周六对调", state: "wait" },
    { id: "r2", kind: "day", title: "11 月 21 日 · 想上班", sub: "11 月 19 日提交 · 已并入排班", state: "done" },
  ]);

  const win = useMemo(() => selectionState(parseISO(today)), [today]);
  const plan = useMemo(() => planOf(thisMonth.year, thisMonth.month), [thisMonth.year, thisMonth.month]);

  const nextPlan = useMemo(() => planOf(win.next.year, win.next.month), [win.next.year, win.next.month]);

  const restPicked = useMemo(
    () => Object.entries(wishes).filter(([, code]) => code === "rest").map(([iso]) => iso).sort(),
    [wishes],
  );

  const picked = useMemo(
    () =>
      Object.entries(wishes)
        .filter(([iso]) => monthOf(iso).month === win.next.month)
        .sort(([a], [b]) => a.localeCompare(b)),
    [wishes, win.next.month],
  );

  const pickCount = useMemo(() => {
    const count = { morning: 0, evening: 0, rest: 0 };
    picked.forEach(([, code]) => {
      count[code] += 1;
    });
    return count;
  }, [picked]);

  const isNext = cursor.year === win.next.year && cursor.month === win.next.month;
  const canEdit = win.open && isNext;
  const publishedNext = win.published && isNext;

  const cursorPlan =
    cursor.year === thisMonth.year && cursor.month === thisMonth.month
      ? plan
      : cursor.year === win.next.year && cursor.month === win.next.month
        ? nextPlan
        : planOf(cursor.year, cursor.month);

  /** 下月还没发布：显示自己标的意愿；已发布或本月：显示排班。 */
  const cells = useMemo(() => {
    if (isNext && !win.published) {
      const mine: Record<string, ShiftCode> = {};
      Object.entries(wishes).forEach(([iso, code]) => {
        const point = monthOf(iso);
        if (point.month === win.next.month) mine[iso] = code;
      });
      return mine;
    }
    return Object.fromEntries(
      monthDates(cursorPlan.year, cursorPlan.month).map((iso) => [
        iso,
        (cursorPlan.roster[iso]?.[staffId] ?? null) as ShiftCode | null,
      ]),
    ) as Record<string, ShiftCode>;
  }, [isNext, win.published, win.next.month, wishes, cursorPlan, staffId]);

  const stats = useMemo(() => {
    if (isNext && !win.published) {
      const mine = restPicked.filter((iso) => monthOf(iso).month === win.next.month);
      return {
        target: nextPlan.target,
        rest: mine.length,
        left: Math.max(0, nextPlan.target - mine.length),
        longest: longestRun(mine),
        estimated: true,
      };
    }
    const dates = monthDates(cursorPlan.year, cursorPlan.month);
    const rest = dates.filter((day) => cursorPlan.roster[day]?.[staffId] === "rest");
    return {
      target: cursorPlan.target,
      rest: rest.length,
      left: cursorPlan.target - rest.length,
      longest: longestRun(rest),
      estimated: false,
    };
  }, [isNext, win.published, win.next.month, restPicked, nextPlan.target, cursorPlan, staffId]);

  const nextShift = useMemo(() => {
    for (let i = 0; i < 30; i += 1) {
      const iso = addDays(today, i);
      const point = monthOf(iso);
      const source =
        point.month === thisMonth.month && point.year === thisMonth.year
          ? plan
          : point.month === win.next.month && point.year === win.next.year
            ? nextPlan
            : planOf(point.year, point.month);
      const code = source.roster[iso]?.[staffId];
      if (code === "morning" || code === "evening") {
        const others = STAFF.filter(
          (item) => item.id !== staffId && source.roster[iso]?.[item.id] && source.roster[iso]?.[item.id] !== "rest",
        );
        return {
          iso,
          code,
          same: others.filter((item) => source.roster[iso][item.id] === code).map((item) => item.name),
          swap: others.filter((item) => source.roster[iso][item.id] !== code).map((item) => item.name),
        };
      }
    }
    return null;
  }, [today, plan, nextPlan, staffId, thisMonth.year, thisMonth.month, win.next.month, win.next.year]);

  const todayCode = (plan.roster[today]?.[staffId] ?? null) as ShiftCode | null;

  const moveMonth = (delta: number) => {
    const next = shiftMonth(cursor.year, cursor.month, delta);
    setCursor(next);
    if (win.published && next.year === win.next.year && next.month === win.next.month) {
      markDutySeen();
    }
  };

  const openDrawer = (iso: string) => {
    setPending(wishes[iso] ?? null);
    setDrawer(iso);
    setNotice(null);
  };

  const applyDay = (iso: string, code: ShiftCode | null) => {
    setWishes((prev) => {
      const next = { ...prev };
      if (code) next[iso] = code;
      else delete next[iso];
      return next;
    });
    setDrawer(null);
    setPending(null);
  };

  const goNext = () => {
    setCursor(win.next);
    setNotice(null);
    if (win.published) markDutySeen();
  };

  const submit = () => {
    const total = picked.length;
    if (total === 0) return;
    const target = `${win.next.month} 月安排`;
    const detail = [
      pickCount.rest ? `休 ${pickCount.rest}` : "",
      pickCount.morning ? `早 ${pickCount.morning}` : "",
      pickCount.evening ? `晚 ${pickCount.evening}` : "",
    ]
      .filter(Boolean)
      .join(" · ");
    setReqs((prev) => [
      {
        id: `m-${Date.now()}`,
        kind: "month",
        title: `${target} · ${detail}`,
        sub: `${shortDate(today)}提交 · 主管 ${win.publishAt}发布`,
        state: "wait",
      },
      ...prev,
    ]);
    setSubmitted({ month: win.next.month, days: picked.map(([iso]) => iso) });
    setDrawer(null);
    setNotice(`${target}已提交：${detail}。主管 ${win.publishAt}发布后生效。`);
  };

  const relative = nextShift ? gapInDays(today, nextShift.iso) : 0;
  const relativeText = relative === 0 ? "今天" : relative === 1 ? "明天" : `还有 ${relative} 天`;
  const todayText =
    todayCode === "morning" ? "今天早班" : todayCode === "evening" ? "今天晚班" : "今天休息";
  const doneDays = submitted && submitted.month === win.next.month ? submitted.days.length : 0;

  return (
    <div className="adm-page duty-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">值班安排</h1>
      </header>

      {nextShift ? (
        <section className="duty-next">
          <div>
            <div className="duty-next__eyebrow">下一个班次</div>
            <div className="duty-next__shift num">
              {shortDate(nextShift.iso)} 周{WEEK_LABEL[weekdayIndexOf(nextShift.iso)]} ·{" "}
              {SHIFT_META[nextShift.code].label}
              <span>{SHIFT_META[nextShift.code].time}</span>
            </div>
            <div className="duty-next__meta">
              {`${relative > 0 ? `${relativeText} 9:00 到岗 · ` : "9:00 到岗 · "}提前 15 分钟交接 · ${todayText}`}
            </div>
          </div>
        </section>
      ) : null}

      {notice ? <div className="duty-notice">{notice}</div> : null}

      <div className="duty-body">
        <section className="adm-card duty-card">
          <div className="duty-card__head">
            <div className="duty-card__title">
              {cursor.month} 月
              {win.published ? (
                <span className="duty-change">
                  <i />
                  有变动
                </span>
              ) : null}
            </div>
            <div className="duty-monthnav">
              <button type="button" aria-label="上个月" onClick={() => moveMonth(-1)}>
                ‹
              </button>
              <span className="num">
                {cursor.year}.{String(cursor.month).padStart(2, "0")}
              </span>
              <button type="button" aria-label="下个月" onClick={() => moveMonth(1)}>
                ›
              </button>
            </div>
          </div>

          <div className="duty-legend">
            <span>
              <i className="duty-dot is-m" />
              早班
            </span>
            <span>
              <i className="duty-dot is-e" />
              晚班
            </span>
            <span className="is-rest">休息</span>
          </div>

          <DutyMonth
            year={cursor.year}
            month={cursor.month}
            cells={cells}
            meId={staffId}
            today={today}
            emptyHint={canEdit}
            onOpenDay={canEdit ? openDrawer : undefined}
          />
        </section>

        <aside className="duty-rail">
          <div className="adm-card duty-rail__card">
            <div className="duty-sec">
              <div className={publishedNext || (win.published && !isNext) ? "duty-cta is-done" : "duty-cta"}>
                <div className="duty-cta__title">
                  {win.published ? `${win.next.month} 月排班已发布` : `${win.next.month} 月休息安排`}
                  {!win.published && picked.length === 0 ? (
                    <span className="duty-cta__todo">待安排</span>
                  ) : null}
                </div>
                {win.published ? (
                  isNext ? null : (
                    <button type="button" className="adm-btn duty-cta__btn" onClick={goNext}>
                      查看 {win.next.month} 月
                    </button>
                  )
                ) : (
                  <button
                    type="button"
                    className="adm-btn adm-btn--primary duty-cta__btn"
                    onClick={goNext}
                  >
                    {doneDays > 0 ? "继续修改" : `选 ${win.next.month} 月的班`}
                  </button>
                )}
              </div>
            </div>

            <div className="duty-sec">
              <div className="duty-sec__head">
                <div className="duty-sec__title">我的申请</div>
                <span className="duty-sec__hint">{reqs.length} 条</span>
              </div>
              <ul className="duty-req">
                {reqs.map((item) => (
                  <li key={item.id}>
                    <div className="duty-req__row">
                      <span className="duty-req__title">{item.title}</span>
                      <span className={item.state === "done" ? "duty-req__state is-done" : "duty-req__state"}>
                        {item.state === "done" ? "已并入排班" : "待主管排班"}
                      </span>
                    </div>
                    <div className="duty-req__sub">{item.sub}</div>
                  </li>
                ))}
              </ul>
            </div>

            <div className="duty-sec">
              <div className="duty-sec__head">
                <div className="duty-sec__title">{cursor.month} 月小结</div>
                {stats.estimated ? <span className="duty-sec__hint">按我的选择</span> : null}
              </div>
              <div className="duty-kv num">
                <div>
                  <span>应休</span>
                  <b>{stats.target}</b>
                  <em>天</em>
                </div>
                <div>
                  <span>{stats.estimated ? "已选休息" : "已排休息"}</span>
                  <b>{stats.rest}</b>
                  <em>天</em>
                </div>
                <div>
                  <span>还差</span>
                  <b className={stats.left > 0 ? "is-warn" : ""}>{stats.left}</b>
                  <em>天</em>
                </div>
                <div>
                  <span>最长连休</span>
                  <b className={stats.longest > 3 ? "is-warn" : ""}>{stats.longest}</b>
                  <em>天</em>
                </div>
              </div>
            </div>
          </div>
        </aside>
      </div>

      {canEdit ? (
        <div className="duty-pickbar">
          <span className="duty-pickbar__sum">
            已标 <b className="num">{picked.length}</b> 天
          </span>
          <span className="duty-pickbar__note">
            {[
              pickCount.rest ? `休 ${pickCount.rest}` : "",
              pickCount.morning ? `早 ${pickCount.morning}` : "",
              pickCount.evening ? `晚 ${pickCount.evening}` : "",
            ]
              .filter(Boolean)
              .join(" · ")}
            {picked.length ? " · " : ""}
            建议休 {nextPlan.target} 天 · 没标的由主管补
          </span>
          <div className="duty-pickbar__end">
            <button
              type="button"
              className="adm-btn adm-btn--primary"
              disabled={picked.length === 0}
              onClick={submit}
            >
              确定提交
            </button>
          </div>
        </div>
      ) : null}

      {drawer ? (
        <Drawer
          onClose={() => setDrawer(null)}
          eyebrow="我的意愿"
          title={`${shortDate(drawer)} 周${WEEK_LABEL[weekdayIndexOf(drawer)]}`}
          footer={
            <>
              <span className="duty-drawer__count">
                本月已标 {picked.length} 天（休 {pickCount.rest}）
              </span>
              <div className="duty-drawer__actions">
                <button
                  type="button"
                  className="adm-btn adm-btn--ghost"
                  onClick={() => setDrawer(null)}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--primary"
                  onClick={() => {
                    if (drawer) applyDay(drawer, pending);
                  }}
                >
                  确定
                </button>
              </div>
            </>
          }
        >
          <div className="duty-pick" role="group" aria-label="当天班次">
            {CODES.map((code) => (
              <button
                key={code}
                type="button"
                aria-pressed={pending === code}
                className={`duty-pick__row${pending === code ? " is-on" : ""}`}
                onClick={() => setPending((prev) => (prev === code ? null : code))}
              >
                <span className="duty-pick__radio" aria-hidden="true" />
                <span className="duty-pick__label">{SHIFT_META[code].label}</span>
                <span className="duty-pick__time">
                  {code === "rest" ? "这天不想上班" : SHIFT_META[code].time}
                </span>
              </button>
            ))}
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}
