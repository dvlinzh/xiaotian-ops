export function maskName(name: string | null | undefined): string {
  if (!name) return "—";
  return name.length <= 1 ? `${name}**` : `${name[0]}**`;
}

export function maskPhone(phone: string | null | undefined): string {
  if (!phone) return "—";
  return phone.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2");
}

export function serverDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const text = /[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  return serverDate(value)?.toLocaleString() ?? "—";
}

export function dueText(due: string | null | undefined): { text: string; overdue: boolean } {
  if (!due) return { text: "未设置", overdue: false };
  const date = serverDate(due);
  if (!date) return { text: "时间无效", overdue: false };
  const diff = date.getTime() - Date.now();
  const minutes = Math.round(Math.abs(diff) / 60000);
  if (diff < 0) return { text: `已超时 ${minutes} 分钟`, overdue: true };
  if (minutes < 60) return { text: `剩余 ${minutes} 分钟`, overdue: false };
  return { text: `剩余 ${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`, overdue: false };
}
