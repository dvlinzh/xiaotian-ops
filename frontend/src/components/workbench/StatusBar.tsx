interface Props {
  message: string;
  onRetry: () => void;
  /** danger 用于「东西加载不出来」，warn 用于「这一步没成」 */
  tone?: "warn" | "danger";
  /** inline 放进会话流里占一行，把消息顶下去；否则浮在工作区顶部 */
  inline?: boolean;
}

export default function StatusBar({ message, onRetry, tone = "warn", inline = false }: Props) {
  if (!message) return null;
  return (
    <div
      className={`wb-alert is-${tone}${inline ? " is-inline" : ""}`}
      role="status"
    >
      <span className="wb-alert-dot" aria-hidden />
      <span className="wb-alert-text">{message}</span>
      <button type="button" className="wb-alert-act" onClick={onRetry}>
        重试
      </button>
    </div>
  );
}
