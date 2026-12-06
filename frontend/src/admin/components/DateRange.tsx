// 日期范围：起 / 止两个原生日期输入。外观归列表管理器，页面只传值。
export default function DateRange({
  from,
  to,
  onFrom,
  onTo,
  label = "按日期筛选",
}: {
  from: string;
  to: string;
  onFrom: (value: string) => void;
  onTo: (value: string) => void;
  label?: string;
}) {
  return (
    <div className="adm-lm__range" role="group" aria-label={label}>
      <label className="adm-lm__range-field">
        <span className="adm-lm__range-label">从</span>
        <input
          className="adm-lm__date"
          type="date"
          value={from}
          max={to || undefined}
          onChange={(event) => onFrom(event.target.value)}
        />
      </label>
      <label className="adm-lm__range-field">
        <span className="adm-lm__range-label">到</span>
        <input
          className="adm-lm__date"
          type="date"
          value={to}
          min={from || undefined}
          onChange={(event) => onTo(event.target.value)}
        />
      </label>
    </div>
  );
}
