import { SHOWCASE_LABEL, SHOWCASE_NOTE } from "../showcase";

/** 演示数据提示条：所有“看起来像真数据”的页面共用这一条。 */
export default function ShowcaseNotice({
  text = SHOWCASE_NOTE,
  compact = false,
}: {
  text?: string;
  compact?: boolean;
}) {
  return (
    <div className={`adm-showcase-note${compact ? " is-compact" : ""}`} role="note">
      <span className="adm-showcase-note__label">{SHOWCASE_LABEL}</span>
      <span className="adm-showcase-note__text">{text}</span>
    </div>
  );
}
