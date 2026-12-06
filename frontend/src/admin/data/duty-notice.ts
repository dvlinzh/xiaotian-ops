import { monthKey, parseISO, shiftMonth, todayISO } from "./shift";

const SEEN_KEY = "ttzm_duty_seen";
export const DUTY_NOTICE_EVENT = "ttzm-duty-notice";

function nextMonthKey(): string {
  const now = parseISO(todayISO());
  const next = shiftMonth(now.getFullYear(), now.getMonth() + 1, 1);
  return monthKey(next.year, next.month);
}

/** 主管每月 25 日发布下月排班，发布之后才算“值班有变动”。 */
export function dutyChanged(): boolean {
  return parseISO(todayISO()).getDate() >= 25;
}

/** 有变动且本人还没点开看过。 */
export function isDutyUnread(): boolean {
  if (!dutyChanged()) return false;
  try {
    return localStorage.getItem(SEEN_KEY) !== nextMonthKey();
  } catch {
    return false;
  }
}

export function markDutySeen(): void {
  try {
    localStorage.setItem(SEEN_KEY, nextMonthKey());
  } catch {
    // 存不了就当看过了，下次再说。
  }
  window.dispatchEvent(new Event(DUTY_NOTICE_EVENT));
}
