interface Props {
  open: boolean;
  onRetry: () => void;
}

/**
 * 轮询连续失败到阈值才出这张卡：这时会话列表和详情都停在旧数据上，
 * 继续操作只会产生更多失败，所以整块盖住，只留「立即重试」。
 * 跟顶部那条 wb-alert 是同一套色和圆角，不另立一套。
 */
export default function OfflineGate({ open, onRetry }: Props) {
  if (!open) return null;
  return (
    <div className="wb-offline" role="alert" aria-live="assertive">
      <div className="wb-offline-card">
        <svg
          className="wb-offline-icon"
          viewBox="0 0 24 24"
          width="28"
          height="28"
          aria-hidden
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
        >
          <path d="M2 8.5a15 15 0 0 1 20 0" />
          <path d="M5.5 12.4a10 10 0 0 1 13 0" />
          <path d="M9 16.2a5 5 0 0 1 6 0" />
          <circle cx="12" cy="19.4" r="1" fill="currentColor" stroke="none" />
          <path d="M3 3l18 18" />
        </svg>
        <b>连接已断开</b>
        <button type="button" className="wb-offline-btn" onClick={onRetry}>
          立即重试
        </button>
      </div>
    </div>
  );
}
