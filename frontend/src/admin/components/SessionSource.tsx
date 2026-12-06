const CHANNEL_LABELS: Record<string, string> = {
  web: "网页",
  wecom: "企业微信",
  feishu: "飞书",
  miniapp: "小程序",
};

export function channelLabel(channel?: string | null): string {
  const key = (channel || "web").trim();
  return CHANNEL_LABELS[key] || key || "网页";
}

/** 历史会话的入口渠道标签，列表和抽屉共用一套文案。 */
export default function SessionSource({ channel }: { channel?: string | null }) {
  return (
    <span className="ops-tag ops-tag--source" title="会话入口渠道">
      {channelLabel(channel)}
    </span>
  );
}
