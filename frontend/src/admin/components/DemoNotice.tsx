import { DEMO_LABEL, DEMO_NOTE } from "../demo";

/** 演示数据提示条：所有“看起来像真数据”的页面共用这一条。 */
export default function DemoNotice({
  text = DEMO_NOTE,
  compact = false,
}: {
  text?: string;
  compact?: boolean;
}) {
  return (
    <div className={`adm-demo-note${compact ? " is-compact" : ""}`} role="note">
      <span className="adm-demo-note__label">{DEMO_LABEL}</span>
      <span className="adm-demo-note__text">{text}</span>
    </div>
  );
}
