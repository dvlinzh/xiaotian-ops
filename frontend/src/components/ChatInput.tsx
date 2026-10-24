import { useRef, useState } from "react";

interface Props {
  onSend: (text: string) => Promise<void>;
  onPickImage: (file: File) => void;
  disabled?: boolean;
  imageDisabled?: boolean;
}

export default function ChatInput({
  onSend,
  onPickImage,
  disabled,
  imageDisabled,
}: Props) {
  const [text, setText] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const submit = async () => {
    const value = text.trim();
    if (!value || disabled) return;
    setText("");
    try {
      await onSend(value);
    } catch {
      setText((current) => current || value);
    }
  };

  return (
    <div className="chat-input">
      <input
        ref={fileRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/gif"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onPickImage(file);
          event.target.value = "";
        }}
      />
      <button
        type="button"
        className="ghost-button"
        onClick={() => fileRef.current?.click()}
        disabled={disabled || imageDisabled}
        aria-label="发送图片"
        title={imageDisabled ? "请先发送文字消息重新开启会话" : "发送证明材料图片"}
      >
        图片
      </button>
      <textarea
        value={text}
        rows={1}
        placeholder="请描述您的问题…"
        disabled={disabled}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            void submit();
          }
        }}
      />
      <button
        type="button"
        className="primary-button"
        onClick={() => void submit()}
        disabled={disabled || !text.trim()}
      >
        发送
      </button>
    </div>
  );
}
