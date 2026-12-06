/**
 * 排班数据层（演示数据 · 记忆重建）
 *
 * 现在全部在浏览器里算，接后端时只需要换掉三个入口：
 *   STAFF        员工名单（后续换 /api/users 里 role=agent 的人）
 *   buildMonth() 生成某个月的排班
 *   todayISO()   今天
 *
 * 规则口径（2026-12 定稿）：
 *   硬约束  每天早班 ≥1、晚班 ≥1；同一天休息 ≤2 人
 *   软约束  每人每月休 8–9 天；单次连休 ≤3 天；每周至少休 1 天；早/晚班偏好
 *   员工指定优先，系统补足到月总量；所有软约束只提示，不阻断。
 */

export type ShiftCode = "morning" | "evening" | "rest";
export type ShiftPref = "morning" | "evening" | "none";

export type Staff = {
  id: string;
  name: string;
  pref: ShiftPref;
};

/** 演示数据 · 记忆重建：3 位来自种子账号，第 4 位是为四班倒补的。 */
export const STAFF: Staff[] = [
  { id: "1000002", name: "李婷", pref: "morning" },
  { id: "1000003", name: "王浩然", pref: "evening" },
  { id: "1000004", name: "周雅", pref: "none" },
  { id: "1000005", name: "陈嘉禾", pref: "evening" },
];

export const STAFF_BY_ID: Record<string, Staff> = Object.fromEntries(
  STAFF.map((item) => [item.id, item]),
);

export const SHIFT_META: Record<ShiftCode, { label: string; short: string; time: string }> = {
  morning: { label: "早班", short: "早", time: "9:00–18:00" },
  evening: { label: "晚班", short: "晚", time: "14:00–22:00" },
  rest: { label: "休息", short: "休", time: "—" },
};

export const PREF_LABEL: Record<ShiftPref, string> = {
  morning: "偏好早班",
  evening: "偏好晚班",
  none: "无偏好",
};

export const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

/* ── 日期工具（一律本地时区，不走 UTC） ───────────────────── */

export function ymd(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function parseISO(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(iso: string, n: number): string {
  const date = parseISO(iso);
  date.setDate(date.getDate() + n);
  return ymd(date);
}

export function todayISO(): string {
  return ymd(new Date());
}

export function daysInMonth(year: number, month: number): number {
  return new Date(year, month, 0).getDate();
}

export function monthDates(year: number, month: number): string[] {
  const total = daysInMonth(year, month);
  return Array.from({ length: total }, (_, i) => ymd(new Date(year, month - 1, i + 1)));
}

export function shiftMonth(year: number, month: number, delta: number) {
  const index = year * 12 + (month - 1) + delta;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

export function monthKey(year: number, month: number): string {
  return `${year}-${String(month).padStart(2, "0")}`;
}

export function monthLabel(year: number, month: number): string {
  return `${year} 年 ${month} 月`;
}

export function weekdayIndexOf(iso: string): number {
  return (parseISO(iso).getDay() + 6) % 7;
}

export function dateLabel(iso: string): string {
  const date = parseISO(iso);
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日 · 周${WEEKDAYS[weekdayIndexOf(iso)]}`;
}

export function shortDate(iso: string): string {
  const date = parseISO(iso);
  return `${date.getMonth() + 1}/${date.getDate()}`;
}

/** 周一为一周的第一天 */
export function weekStart(iso: string): string {
  return addDays(iso, -weekdayIndexOf(iso));
}

/** 月历格子：前面补空位，末尾补满整周 */
export function calendarCells(year: number, month: number): (string | null)[] {
  const offset = weekdayIndexOf(ymd(new Date(year, month - 1, 1)));
  const cells: (string | null)[] = Array.from({ length: offset }, () => null);
  cells.push(...monthDates(year, month));
  while (cells.length % 7 !== 0) cells.push(null);
  return cells;
}

/** 只标固定日期的法定节假日，调休与农历节气不在这里编。 */
const FIXED_HOLIDAYS: Record<string, string> = {
  "01-01": "元旦",
  "05-01": "劳动节",
  "10-01": "国庆",
};

export function holidayOf(iso: string): string | null {
  return FIXED_HOLIDAYS[iso.slice(5)] ?? null;
}

export function isWeekend(iso: string): boolean {
  return weekdayIndexOf(iso) >= 5;
}

/* ── 排班 ─────────────────────────────────────────────────── */

export type Roster = Record<string, Record<string, ShiftCode>>;
export type RequestMap = Record<string, string[]>;

export type IssueLevel = "danger" | "warn";

export type Issue = {
  level: IssueLevel;
  date?: string;
  staffId?: string;
  text: string;
};

export type MonthPlan = {
  year: number;
  month: number;
  roster: Roster;
  issues: Issue[];
  /** 员工指定撞车这类问题，重算排班才会变 */
  requestIssues: Issue[];
  /** 排班表本身的问题，手动改一次就要重算 */
  rosterIssues: Issue[];
  target: number;
};

/** 每人每月应休天数：自然日 × 2/7，四舍五入 */
export function monthTarget(year: number, month: number): number {
  return Math.round((daysInMonth(year, month) * 2) / 7);
}

function blockLength(iso: string, set: Set<string>): number {
  let len = 1;
  let cursor = iso;
  for (;;) {
    const prev = addDays(cursor, -1);
    if (!set.has(prev)) break;
    len += 1;
    cursor = prev;
  }
  cursor = iso;
  for (;;) {
    const next = addDays(cursor, 1);
    if (!set.has(next)) break;
    len += 1;
    cursor = next;
  }
  return len;
}

function runIfAdded(iso: string, set: Set<string>): number {
  const probe = new Set(set);
  probe.add(iso);
  return blockLength(iso, probe);
}

function minGapToSet(iso: string, set: Set<string>): number {
  if (set.size === 0) return 3;
  let best = 99;
  set.forEach((day) => {
    const gap = Math.abs(
      Math.round((parseISO(iso).getTime() - parseISO(day).getTime()) / 86400000),
    );
    if (gap < best) best = gap;
  });
  return best;
}

function longestRunIn(iso: string[], set: Set<string>): number {
  let longest = 0;
  iso.forEach((day) => {
    if (!set.has(day)) return;
    const len = blockLength(day, set);
    if (len > longest) longest = len;
  });
  return longest;
}

function fullWeeksIn(year: number, month: number): string[] {
  const keys = new Set<string>();
  monthDates(year, month).forEach((day) => keys.add(weekStart(day)));
  return [...keys].filter((start) => {
    const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
    return days.every((day) => day.slice(0, 7) === monthKey(year, month));
  });
}

function buildCore(
  year: number,
  month: number,
  requests: RequestMap,
  carry: Record<string, Set<string>>,
): MonthPlan {
  const dates = monthDates(year, month);
  const requestIssues: Issue[] = [];
  const target = monthTarget(year, month);

  // 这个月里谁哪天休（只含本月，用来算每天名额）
  const monthRest: Record<string, Set<string>> = {};
  // 含上月延续，用来判断连休是否超限
  const allRest: Record<string, Set<string>> = {};
  STAFF.forEach((staff) => {
    monthRest[staff.id] = new Set();
    allRest[staff.id] = new Set(carry[staff.id] ?? []);
  });
  const restCount: Record<string, number> = {};
  dates.forEach((day) => {
    restCount[day] = 0;
  });

  // 1. 员工指定的先占位，同一天只放 2 人
  dates.forEach((day) => {
    const wants = STAFF.filter((staff) => (requests[staff.id] ?? []).includes(day));
    if (wants.length === 0) return;
    wants.slice(0, 2).forEach((staff) => {
      monthRest[staff.id].add(day);
      allRest[staff.id].add(day);
      restCount[day] += 1;
    });
    if (wants.length > 2) {
      requestIssues.push({
        level: "danger",
        date: day,
        text: `${dateLabel(day)} 有 ${wants.length} 人指定休息，当天只放 2 人，${wants
          .slice(2)
          .map((staff) => staff.name)
          .join("、")} 需要换一天`,
      });
    }
  });

  // 2. 不够的按「当天人少、两块休息之间隔够 5 天、尽量凑成两连休」补足
  STAFF.forEach((staff) => {
    const mine = monthRest[staff.id];
    let need = target - mine.size;
    if (need <= 0) return;

    const weekRest: Record<string, number> = {};
    mine.forEach((day) => {
      const key = weekStart(day);
      weekRest[key] = (weekRest[key] ?? 0) + 1;
    });

    const usable = (day: string, minGap: number) => {
      if (mine.has(day)) return false;
      if (restCount[day] >= 2) return false;
      if (runIfAdded(day, allRest[staff.id]) > 3) return false;
      if (mine.size > 0 && minGapToSet(day, mine) < minGap) return false;
      return true;
    };

    const score = (day: string) => {
      const week = weekRest[weekStart(day)] ?? 0;
      return restCount[day] * 1000 + (week >= 2 ? 300 : week === 0 ? -60 : 0);
    };

    const take = (day: string) => {
      mine.add(day);
      allRest[staff.id].add(day);
      restCount[day] += 1;
      const key = weekStart(day);
      weekRest[key] = (weekRest[key] ?? 0) + 1;
      need -= 1;
    };

    // 两块休息之间至少隔 5 天，排不下就逐级放宽
    while (need > 0) {
      let picked: string | null = null;
      for (const minGap of [5, 4, 3, 2]) {
        const pool = dates.filter((day) => usable(day, minGap));
        if (pool.length === 0) continue;
        pool.sort((a, b) => score(a) - score(b));
        picked = pool[0];
        break;
      }
      if (!picked) break;
      take(picked);
      if (need <= 0) break;

      // 凑成两连休：优先往后接一天，接不上就往前
      const partner = [addDays(picked, 1), addDays(picked, -1)]
        .filter((day) => dates.includes(day))
        .filter((day) => usable(day, 1))
        .filter((day) => runIfAdded(day, allRest[staff.id]) <= 2)
        .sort((a, b) => score(a) - score(b))[0];
      if (partner) take(partner);
    }
  });

  // 3. 分早晚班：偏好优先，偏好拉平兜底
  const roster: Roster = {};
  const morningTotal: Record<string, number> = {};
  const eveningTotal: Record<string, number> = {};
  STAFF.forEach((staff) => {
    morningTotal[staff.id] = 0;
    eveningTotal[staff.id] = 0;
  });
  dates.forEach((day) => {
    roster[day] = {};
  });

  const affinity = (staff: Staff) => {
    const base = staff.pref === "morning" ? 45 : staff.pref === "evening" ? -45 : 0;
    return base + (eveningTotal[staff.id] - morningTotal[staff.id]) * 6;
  };

  dates.forEach((day) => {
    STAFF.forEach((staff) => {
      if (monthRest[staff.id].has(day)) roster[day][staff.id] = "rest";
    });
    const workers = STAFF.filter((staff) => !monthRest[staff.id].has(day));
    if (workers.length === 0) return;
    if (workers.length === 1) {
      const only = workers[0];
      roster[day][only.id] = "morning";
      morningTotal[only.id] += 1;
      return;
    }
    const morningNeed = Math.max(
      1,
      Math.min(workers.length - 1, Math.round(workers.length / 2)),
    );
    const ranked = [...workers].sort((a, b) => affinity(b) - affinity(a));
    ranked.forEach((staff, index) => {
      if (index < morningNeed) {
        roster[day][staff.id] = "morning";
        morningTotal[staff.id] += 1;
      } else {
        roster[day][staff.id] = "evening";
        eveningTotal[staff.id] += 1;
      }
    });
  });

  const rosterIssues = inspectRoster(year, month, roster);
  return {
    year,
    month,
    roster,
    issues: [...requestIssues, ...rosterIssues],
    requestIssues,
    rosterIssues,
    target,
  };
}

/** 只校验排班表本身：手动调整之后也要用它重算一遍。 */
export function inspectRoster(year: number, month: number, roster: Roster): Issue[] {
  const dates = monthDates(year, month);
  const issues: Issue[] = [];
  const target = monthTarget(year, month);
  const weeks = fullWeeksIn(year, month);

  dates.forEach((day) => {
    const row = roster[day] ?? {};
    const morning = STAFF.filter((staff) => row[staff.id] === "morning").length;
    const evening = STAFF.filter((staff) => row[staff.id] === "evening").length;
    const rest = STAFF.filter((staff) => row[staff.id] === "rest").length;
    if (morning === 0) {
      issues.push({ level: "danger", date: day, text: `${dateLabel(day)} 早班没人` });
    }
    if (evening === 0) {
      issues.push({ level: "danger", date: day, text: `${dateLabel(day)} 晚班没人` });
    }
    if (rest > 2) {
      issues.push({
        level: "danger",
        date: day,
        text: `${dateLabel(day)} 有 ${rest} 人同时休息，超过 2 人上限`,
      });
    }
  });

  STAFF.forEach((staff) => {
    const mine = new Set(dates.filter((day) => roster[day]?.[staff.id] === "rest"));
    const gap = target - mine.size;
    if (gap >= 2) {
      issues.push({
        level: "warn",
        staffId: staff.id,
        text: `${staff.name} 本月休 ${mine.size} 天，比 ${target} 天的目标少 ${gap} 天`,
      });
    }
    if (gap <= -2) {
      issues.push({
        level: "warn",
        staffId: staff.id,
        text: `${staff.name} 本月休 ${mine.size} 天，比 ${target} 天的目标多 ${-gap} 天`,
      });
    }
    const longest = longestRunIn(dates, mine);
    if (longest > 3) {
      issues.push({
        level: "warn",
        staffId: staff.id,
        text: `${staff.name} 有 ${longest} 天连休，超过 3 天上限`,
      });
    }
    const emptyWeeks = weeks.filter((start) =>
      Array.from({ length: 7 }, (_, i) => addDays(start, i)).every((day) => !mine.has(day)),
    );
    if (emptyWeeks.length > 0) {
      issues.push({
        level: "warn",
        staffId: staff.id,
        text: `${staff.name} 有 ${emptyWeeks.length} 周一天没休`,
      });
    }
  });

  return issues;
}

const historyCache = new Map<string, MonthPlan>();

function buildHistory(year: number, month: number): MonthPlan {
  const key = monthKey(year, month);
  const hit = historyCache.get(key);
  if (hit) return hit;
  const prev = shiftMonth(year, month, -1);
  const prevPlan = historyCache.get(monthKey(prev.year, prev.month));
  const carry: Record<string, Set<string>> = {};
  const tail = prevPlan ? monthDates(prev.year, prev.month).slice(-4) : [];
  STAFF.forEach((staff) => {
    const set = new Set<string>();
    tail.forEach((day) => {
      if (prevPlan?.roster[day]?.[staff.id] === "rest") set.add(day);
    });
    carry[staff.id] = set;
  });
  const plan = buildCore(year, month, {}, carry);
  historyCache.set(key, plan);
  return plan;
}

export function buildMonth(year: number, month: number, requests: RequestMap = {}): MonthPlan {
  const prev = shiftMonth(year, month, -1);
  const prevPlan = buildHistory(prev.year, prev.month);
  const carry: Record<string, Set<string>> = {};
  const tail = monthDates(prev.year, prev.month).slice(-4);
  STAFF.forEach((staff) => {
    const set = new Set<string>();
    tail.forEach((day) => {
      if (prevPlan.roster[day]?.[staff.id] === "rest") set.add(day);
    });
    carry[staff.id] = set;
  });
  return buildCore(year, month, requests, carry);
}

/** 往前推 count 个月（不含当月） */
export function historyPlans(
  year: number,
  month: number,
  count: number,
): MonthPlan[] {
  const plans: MonthPlan[] = [];
  for (let i = 1; i <= count; i += 1) {
    const point = shiftMonth(year, month, -i);
    plans.push(buildHistory(point.year, point.month));
  }
  return plans;
}

/* ── 汇总 ─────────────────────────────────────────────────── */

export type StaffSummary = {
  staff: Staff;
  rest: number;
  target: number;
  morning: number;
  evening: number;
  longest: number;
  emptyWeeks: number;
  issues: Issue[];
};

export function summarize(
  plan: MonthPlan,
  issues: Issue[] = plan.issues,
): StaffSummary[] {
  const dates = monthDates(plan.year, plan.month);
  const weeks = fullWeeksIn(plan.year, plan.month);
  return STAFF.map((staff) => {
    const restDays = dates.filter((day) => plan.roster[day]?.[staff.id] === "rest");
    const mine = new Set(restDays);
    return {
      staff,
      rest: restDays.length,
      target: plan.target,
      morning: dates.filter((day) => plan.roster[day]?.[staff.id] === "morning").length,
      evening: dates.filter((day) => plan.roster[day]?.[staff.id] === "evening").length,
      longest: longestRunIn(dates, mine),
      emptyWeeks: weeks.filter((start) =>
        Array.from({ length: 7 }, (_, i) => addDays(start, i)).every((day) => !mine.has(day)),
      ).length,
      issues: issues.filter((item) => item.staffId === staff.id),
    };
  });
}

export type RangeStat = {
  months: number;
  rest: number;
  target: number;
  morning: number;
  evening: number;
  longest: number;
  perMonth: { label: string; rest: number; morning: number; evening: number }[];
};

export function rangeStat(plans: MonthPlan[], staffId: string): RangeStat {
  let rest = 0;
  let target = 0;
  let morning = 0;
  let evening = 0;
  let longest = 0;
  const perMonth: RangeStat["perMonth"] = [];
  plans.forEach((plan) => {
    const dates = monthDates(plan.year, plan.month);
    const restDays = dates.filter((day) => plan.roster[day]?.[staffId] === "rest");
    const mine = new Set(restDays);
    rest += restDays.length;
    target += plan.target;
    const m = dates.filter((day) => plan.roster[day]?.[staffId] === "morning").length;
    const e = dates.filter((day) => plan.roster[day]?.[staffId] === "evening").length;
    morning += m;
    evening += e;
    longest = Math.max(longest, longestRunIn(dates, mine));
    perMonth.push({ label: `${plan.month} 月`, rest: restDays.length, morning: m, evening: e });
  });
  perMonth.reverse();
  return { months: plans.length, rest, target, morning, evening, longest, perMonth };
}

/* ── 手动调整 ─────────────────────────────────────────────── */

export type OverrideMap = Record<string, ShiftCode>;

export function overrideKey(day: string, staffId: string): string {
  return `${day}|${staffId}`;
}

export function applyOverrides(roster: Roster, overrides: OverrideMap): Roster {
  const keys = Object.keys(overrides);
  if (keys.length === 0) return roster;
  const next: Roster = {};
  Object.entries(roster).forEach(([day, row]) => {
    next[day] = { ...row };
  });
  keys.forEach((key) => {
    const [day, staffId] = key.split("|");
    next[day] = next[day] ?? {};
    next[day][staffId] = overrides[key];
  });
  return next;
}

/* ── 当月窗口 ─────────────────────────────────────────────── */

/** 每月 20 日开窗选下月。返回下月目标与截止提示。 */
export function selectionWindow(now = new Date()) {
  const day = now.getDate();
  const next = shiftMonth(now.getFullYear(), now.getMonth() + 1, 1);
  return {
    targetYear: next.year,
    targetMonth: next.month,
    open: day >= 20,
    deadline: `${now.getMonth() + 1} 月 20 日`,
    opensAt: `${now.getMonth() + 1} 月 20 日`,
  };
}

/** 当天在岗情况，工作台和主管页都用它回答「现在谁在」 */
export function onDutyToday(plan: MonthPlan, iso = todayISO()) {
  const row = plan.roster[iso] ?? {};
  return {
    morning: STAFF.filter((staff) => row[staff.id] === "morning"),
    evening: STAFF.filter((staff) => row[staff.id] === "evening"),
    rest: STAFF.filter((staff) => row[staff.id] === "rest"),
  };
}
