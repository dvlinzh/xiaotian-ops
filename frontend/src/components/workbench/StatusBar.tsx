interface Props {
  message: string;
  onRetry: () => void;
}

export default function StatusBar({ message, onRetry }: Props) {
  if (!message) return null;
  return (
    <div className="wb-statusbar" role="status">
      <span className="wb-status-dot" aria-hidden />
      <span>{message}</span>
      <button type="button" className="wb-link" onClick={onRetry}>
        重试
      </button>
    </div>
  );
}
