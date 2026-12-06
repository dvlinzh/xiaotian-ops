import { useEffect, useMemo, useState } from "react";

import { api } from "../../api";
import { markInboxSeen } from "../../inbox";

import {
  SHIFT_META,
  STAFF,
  WEEKDAYS,
  applyOverrides,
  buildMonth,
  calendarCells,
  dateLabel,
  inspectRoster,
  monthDates,
  monthKey,
  monthLabel,
  overrideKey,
  parseISO,
  shiftMonth,
  summarize,
  todayISO,
} from "../data/shift";
import type { Issue, OverrideMap, RequestMap, ShiftCode } from "../data/shift";
import Drawer from "../components/Drawer";
import "./shift-schedule.css";

const NOW = new Date();
const THIS_YEAR = NOW.getFullYear();
const THIS_MONTH = NOW.getMonth() + 1;

/** 演示数据 · 记忆重建：模拟客服在窗口里勾好的休息日。 */
function showcaseRequests(year: number, month: number): RequestMap {
  const dates = monthDates(year, month);
  const pick = (index: number) => dates[Math.min(index, dates.length - 1)];
  return {
    "1000002": [pick(4), pick(5)],
    "1000003": [pick(7), pick(11), pick(12)],
    "1000004": [pick(7)],
    "1000005": [pick(7), pick(25), pick(26)],
  };
}

function requestsFor(year: number, month: number): RequestMap {
  const key = monthKey(year, month);
  if (key < monthKey(THIS_YEAR, THIS_MONTH)) return {};
  return showcaseRequests(year, month);
}

type TeamMonthProps = {
  year: number;
  month: number;
  roster: Record<string, Record<string, ShiftCode>>;
  today: string;
  focusId: string | null;
  flag: { days: string[]; level: "danger" | "warn" } | null;
  onOpenDay: (iso: string) => void;
};

function TeamMonth({ year, month, roster, today, focusId, flag, onOpenDay }: TeamMonthProps) {
  const cells = calendarCells(year, month);

  return (
    <div className="sch-cal">
      {WEEKDAYS.map((label) => (
        <div className="sch-cal__wk" key={label}>
          周{label}
        </div>
      ))}
      {cells.map((iso, index) => {
        if (!iso) return <div className="sch-day is-blank" key={`blank-${index}`} />;
        const day = parseISO(iso).getDate();
        const row = roster[iso] ?? {};
        const morning = STAFF.filter((staff) => row[staff.id] === "morning");
        const evening = STAFF.filter((staff) => row[staff.id] === "evening");
        const rest = STAFF.filter((staff) => row[staff.id] === "rest");
        const names = (list: typeof STAFF) => list.map((staff) => staff.name).join("、");
        const offDay = Boolean(focusId && row[focusId] === "rest");
        const past = iso < today;
        const flagged = flag?.days.includes(iso) ?? false;

        return (
          <button
            type="button"
            className={[
              "sch-day",
              iso === today ? "is-today" : "",
              past ? "is-past" : "",
              offDay ? "is-off" : "",
              flagged ? (flag?.level === "danger" ? "is-flag-danger" : "is-flag-warn") : "",
            ]
              .filter(Boolean)
              .join(" ")}
            key={iso}
            onClick={() => onOpenDay(iso)}
            title={`${dateLabel(iso)} · 早 ${names(morning) || "无人"} · 晚 ${
              names(evening) || "无人"
            } · 休 ${rest.length} 人`}
          >
            <span className="sch-day__n">{day}</span>
            <span className="sch-day__line is-m">
              <i />
              {morning.length > 0 ? <span className="sch-day__names">{names(morning)}</span> : <em>无人</em>}
            </span>
            <span className="sch-day__line is-e">
              <i />
              {evening.length > 0 ? <span className="sch-day__names">{names(evening)}</span> : <em>无人</em>}
            </span>
            <span className="sch-day__rest">休 {rest.length}</span>
          </button>
        );
      })}
    </div>
  );
}

type Stage = "draft" | "confirmed" | "published";

export default function ShiftSchedule() {
  const [cursor, setCursor] = useState(() => shiftMonth(THIS_YEAR, THIS_MONTH, 1));
  const [stages, setStages] = useState<Record<string, Stage>>({});
  const [dirty, setDirty] = useState(false);
  const [overrides, setOverrides] = useState<Record<string, OverrideMap>>({});
  const [focusId, setFocusId] = useState<string | null>(null);
  const [flag, setFlag] = useState<{ days: string[]; level: "danger" | "warn" } | null>(null);
  const [openDay, setOpenDay] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);

  const key = monthKey(cursor.year, cursor.month);

  // 进过排班页就算看过「待发布」；同时把服务端的发布状态读回来，刷新不丢
  useEffect(() => {
    void markInboxSeen("schedule");
    api
      .dutyStages()
      .then((data) => {
        const next: Record<string, Stage> = {};
        for (const [month, info] of Object.entries(data.stages ?? {})) {
          if (info && typeof info.stage === "string") next[month] = info.stage as Stage;
        }
        if (Object.keys(next).length) setStages((prev) => ({ ...next, ...prev }));
      })
      .catch(() => {
        /* 读不回来就按本地默认走 */
      });
  }, []);

  /** 发布状态落库：主管确认后，客服那边才会有「值班有变动」 */
  const syncStage = (month: string, next: Stage) => {
    void api.setDutyStage(month, next).catch(() => {
      /* 记不上不影响本页操作 */
    });
  };

  const requests = useMemo(
    () => requestsFor(cursor.year, cursor.month),
    [cursor.year, cursor.month],
  );
  const basePlan = useMemo(
    () => buildMonth(cursor.year, cursor.month, requests),
    [cursor.year, cursor.month, requests],
  );

  const plan = useMemo(() => {
    const monthOverrides = overrides[key] ?? {};
    if (Object.keys(monthOverrides).length === 0) return basePlan;
    const roster = applyOverrides(basePlan.roster, monthOverrides);
    const rosterIssues = inspectRoster(basePlan.year, basePlan.month, roster);
    return {
      ...basePlan,
      roster,
      rosterIssues,
      issues: [...basePlan.requestIssues, ...rosterIssues],
    };
  }, [basePlan, overrides, key]);

  const summaries = useMemo(() => summarize(plan), [plan]);
  const hardIssues = plan.issues.filter((item) => item.level === "danger");
  const softIssues = plan.issues.filter((item) => item.level === "warn");
  const today = todayISO();
  const stage: Stage =
    stages[key] ?? (key <= monthKey(THIS_YEAR, THIS_MONTH) ? "published" : "draft");
  const published = stage === "published";
  const selected = focusId ? summaries.find((item) => item.staff.id === focusId) : null;
  const canEditDay = (iso: string) => iso >= today;

  const move = (delta: number) => {
    setCursor((prev) => shiftMonth(prev.year, prev.month, delta));
    setOpenDay(null);
    setFlag(null);
    setDirty(false);
    setNotice(null);
  };

  const setShift = (day: string, staffId: string, next: ShiftCode) => {
    if (!canEditDay(day)) {
      setNotice({ tone: "warn", text: `${dateLabel(day)} 已经过去或已发布，不能再改。` });
      return;
    }
    const row = plan.roster[day] ?? {};
    if (row[staffId] === next) return;
    const restOthers = STAFF.filter(
      (staff) => staff.id !== staffId && row[staff.id] === "rest",
    ).length;
    const morningOthers = STAFF.filter(
      (staff) => staff.id !== staffId && row[staff.id] === "morning",
    ).length;
    const eveningOthers = STAFF.filter(
      (staff) => staff.id !== staffId && row[staff.id] === "evening",
    ).length;

    if (next === "rest" && restOthers >= 2) {
      setNotice({ tone: "warn", text: `${dateLabel(day)} 已经有 2 人休息，先换掉一个再改。` });
      return;
    }
    if (next !== "morning" && morningOthers === 0) {
      setNotice({ tone: "warn", text: `${dateLabel(day)} 改完就没有早班了，先补一个人。` });
      return;
    }
    if (next !== "evening" && eveningOthers === 0) {
      setNotice({ tone: "warn", text: `${dateLabel(day)} 改完就没有晚班了，先补一个人。` });
      return;
    }
    setOverrides((prev) => ({
      ...prev,
      [key]: { ...(prev[key] ?? {}), [overrideKey(day, staffId)]: next },
    }));
    setStages((prev) => ({ ...prev, [key]: "draft" }));
    setDirty(true);
    setNotice(null);  };

  const autoSchedule = () => {
    if (published) return;
    setOverrides((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    setStages((prev) => ({ ...prev, [key]: "draft" }));
    setDirty(true);
    setNotice({ tone: "ok", text: "系统按员工提交排完了，先确认，再发布。" });
  };

  const confirmSchedule = () => {
    setStages((prev) => ({ ...prev, [key]: "confirmed" }));
    syncStage(key, "confirmed");
    setDirty(false);
    setNotice({ tone: "ok", text: "草稿已确认，可以发布了。" });
  };

  const publish = () => {
    setStages((prev) => ({ ...prev, [key]: "published" }));
    syncStage(key, "published");
    setDirty(false);
    setNotice({
      tone: "ok",
      text: `${monthLabel(cursor.year, cursor.month)}排班已发布，客服可以看到；之后再改让客服直接找你。`,
    });
  };

  const unpublish = () => {
    setStages((prev) => ({ ...prev, [key]: "confirmed" }));
    syncStage(key, "confirmed");
    setDirty(false);
    setNotice({ tone: "warn", text: "已撤回，客服暂时看不到；改动需要重新确认再发布。" });
  };

  const dayDetail = openDay ? plan.roster[openDay] ?? {} : {};
  const dayCount = {
    morning: STAFF.filter((staff) => dayDetail[staff.id] === "morning").length,
    evening: STAFF.filter((staff) => dayDetail[staff.id] === "evening").length,
    rest: STAFF.filter((staff) => dayDetail[staff.id] === "rest").length,
  };

  return (
    <div className="adm-page sch-page">
      <header className="adm-page-head adm-page-head--rule">
        <div>
          <h1 className="adm-page-title">
            排班管理
            <span className="adm-badge adm-badge--muted">演示数据</span>
          </h1>
          <p className="adm-page-sub">
            早班 {SHIFT_META.morning.time} · 晚班 {SHIFT_META.evening.time} · 每天两班各至少 1 人，同一天最多 2
            人休息
          </p>
        </div>
        {selected ? (
          <div className="sch-who">
            <b>{selected.staff.name}</b> · 应休 {selected.target} · 已休 {selected.rest}
            <button type="button" onClick={() => setFocusId(null)}>
              取消选中
            </button>
          </div>
        ) : null}
      </header>

      {notice ? (
        <div className={notice.tone === "ok" ? "sch-notice is-ok" : "sch-notice is-warn"}>
          {notice.text}
        </div>
      ) : null}

      <div className="sch-body">
        <section className="adm-card sch-card">
          <div className="sch-card__head">
            <div className="sch-card__title">{cursor.month} 月排班</div>
            <div className="sch-monthnav">
              <button type="button" aria-label="上个月" onClick={() => move(-1)}>
                ‹
              </button>
              <span className="num">
                {cursor.year}.{String(cursor.month).padStart(2, "0")}
              </span>
              <button type="button" aria-label="下个月" onClick={() => move(1)}>
                ›
              </button>
            </div>
          </div>

          <div className="sch-legend">
            <span>
              <i className="sch-dot is-m" />
              早班
            </span>
            <span>
              <i className="sch-dot is-e" />
              晚班
            </span>
            <span className="is-rest">休息人数</span>
            {flag ? (
              <button type="button" className="sch-legend__hint is-flag" onClick={() => setFlag(null)}>
                已定位 {flag.days.length === 1 ? dateLabel(flag.days[0]) : `${flag.days.length} 天`} · 清除
              </button>
            ) : null}
          </div>

          <TeamMonth
            year={cursor.year}
            month={cursor.month}
            roster={plan.roster}
            today={today}
            focusId={focusId}
            flag={flag}
            onOpenDay={(day) => {
              setOpenDay(day);
              setNotice(null);
            }}
          />
        </section>

        <aside className="sch-rail">
          <div className="adm-card sch-rail__card">
            <div className="sch-sec">
              <div className={published ? "sch-pub is-done" : "sch-pub"}>
                <div className="sch-pub__label">
                  {published ? "已发布" : stage === "confirmed" ? "已确认 · 待发布" : "草稿"}
                </div>
                <div className="sch-pub__title">{monthLabel(cursor.year, cursor.month)}排班</div>
                <div className="sch-pub__meta">
                  {published
                    ? "客服已可见 · 再改让客服直接找你"
                    : stage === "confirmed"
                      ? "内容已确认，发布后客服才能看到"
                      : dirty
                        ? "有改动没确认 · 已自动保存为草稿"
                        : "系统初稿 · 自动排或手动改都行"}
                </div>
                {published ? (
                  <button type="button" className="adm-btn sch-pub__btn" onClick={unpublish}>
                    撤回为草稿
                  </button>
                ) : stage === "confirmed" ? (
                  <button type="button" className="adm-btn adm-btn--primary sch-pub__btn" onClick={publish}>
                    发布排班
                  </button>
                ) : (
                  <button
                    type="button"
                    className="adm-btn adm-btn--primary sch-pub__btn"
                    onClick={confirmSchedule}
                  >
                    {dirty ? "确认排班" : "确认系统初稿"}
                  </button>
                )}
              </div>
              <button
                type="button"
                className="adm-btn sch-auto"
                disabled={published}
                onClick={autoSchedule}
              >
                自动排班
              </button>
            </div>

            <div className="sch-sec">
              <div className="sch-sec__head">
                <div className="sch-sec__title">需要注意</div>
                <span className="sch-sec__hint">
                  {hardIssues.length + softIssues.length === 0
                    ? "没有冲突"
                    : `必须改 ${hardIssues.length} · 提示 ${softIssues.length}`}
                </span>
              </div>
              {plan.issues.length === 0 ? (
                <div className="sch-empty">没有冲突。</div>
              ) : (
                <ul className="sch-issues">
                  {[...hardIssues, ...softIssues].slice(0, 4).map((item: Issue, index) => (
                    <li key={index} className={item.level === "danger" ? "is-danger" : undefined}>
                      <button
                        type="button"
                        disabled={!item.date}
                        onClick={() =>
                          item.date && setFlag({ days: [item.date], level: item.level })
                        }
                      >
                        <span className="sch-issues__tag">
                          {item.level === "danger" ? "必须改" : "提示"}
                        </span>
                        <span>{item.text}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {plan.issues.length > 4 ? (
                <div className="sch-hint">另有 {plan.issues.length - 4} 条。</div>
              ) : null}
            </div>

            <div className="sch-sec">
              <div className="sch-sec__head">
                <div className="sch-sec__title">人员</div>
              </div>
              <ul className="sch-staff">
                {summaries.map((item) => (
                  <li key={item.staff.id}>
                    <button
                      type="button"
                      className={focusId === item.staff.id ? "is-on" : undefined}
                      onClick={() =>
                        setFocusId((prev) => (prev === item.staff.id ? null : item.staff.id))
                      }
                    >
                      <span className="sch-staff__top">
                        <span className="sch-staff__name">{item.staff.name}</span>
                        <span className="sch-staff__num num">
                          {item.rest}/{item.target}
                        </span>
                      </span>
                      {item.rest < item.target ? (
                        <span className="sch-staff__bar">
                          <i style={{ width: `${Math.min(100, Math.round((item.rest / item.target) * 100))}%` }} />
                        </span>
                      ) : null}
                      <span className="sch-staff__foot">
                        <span>
                          {requests[item.staff.id]?.length
                            ? `提交 ${requests[item.staff.id].length} 天休息`
                            : "还没提交休息日"}
                        </span>
                        <span>连休 {item.longest}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </aside>
      </div>

      <div className="sch-foot">
        <span>
          {published ? "客服端已同步这份排班" : stage === "confirmed" ? "已确认，等发布" : "草稿只有你能看到"}
        </span>
        <i>·</i>
        <span>发布后要改，让客服直接找你</span>
        <a href="#rule">排班规则</a>
      </div>

      {openDay ? (
        <Drawer
          onClose={() => setOpenDay(null)}
          eyebrow="手动调整"
          title={dateLabel(openDay)}
          footer={
            <div className="sch-drawer__foot">
              <div className="sch-drawer__count">
                当天：早 {dayCount.morning} 人 · 晚 {dayCount.evening} 人 · 休 {dayCount.rest} 人
              </div>
              <p className="sch-drawer__note">
                {openDay < today
                  ? "已经过去的日期，只能看不能改"
                  : stage === "published"
                    ? "改完会退回草稿，要重新确认发布"
                    : stage === "confirmed"
                      ? "已确认 · 改完要重新确认"
                      : "改动自动保存为草稿"}
              </p>
            </div>
          }
        >
          <div className="sch-drawer__list">
            {STAFF.map((staff) => {
              const current = (dayDetail[staff.id] ?? "rest") as ShiftCode;
              return (
                <div className="sch-line" key={staff.id}>
                  <span className="sch-line__name">{staff.name}</span>
                  <div className="sch-seg" role="group" aria-label={`${staff.name}的班次`}>
                    {(["morning", "evening", "rest"] as ShiftCode[]).map((code) => (
                      <button
                        key={code}
                        type="button"
                        aria-pressed={current === code}
                        className={`sch-seg__btn is-${code}${current === code ? " is-on" : ""}`}
                        disabled={!canEditDay(openDay)}
                        onClick={() => setShift(openDay, staff.id, code)}
                      >
                        {SHIFT_META[code].short}
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}


