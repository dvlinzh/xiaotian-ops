import { useRef, useState } from "react";

interface Props {
  onSend: (text: string) => Promise<void>;
  onPickImage?: (file: File) => void;
  disabled?: boolean;
  imageDisabled?: boolean;
  /** 传入即受控（演示模式自动填词）；不传时组件自己维护输入内容。 */
  text?: string;
  onTextChange?: (text: string) => void;
  readOnly?: boolean;
}

export default function ChatInput({
  onSend,
  onPickImage,
  disabled,
  imageDisabled,
  text,
  onTextChange,
  readOnly,
}: Props) {
  const [innerText, setInnerText] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const controlled = text !== undefined;
  const value = controlled ? text : innerText;
  const update = (next: string) => {
    if (controlled) onTextChange?.(next);
    else setInnerText(next);
  };

  const submit = async () => {
    const trimmed = value.trim();
    if (!trimmed || disabled) return;
    if (!controlled) setInnerText("");
    try {
      await onSend(trimmed);
    } catch {
      if (!controlled) setInnerText((current) => current || trimmed);
    }
  };

  return (
    <div className="chat-input">
      {onPickImage ? (
        <>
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
        </>
      ) : null}
      <textarea
        value={value}
        rows={1}
        placeholder="请描述您的问题…"
        disabled={disabled}
        readOnly={readOnly}
        aria-readonly={readOnly || undefined}
        onChange={(event) => update(event.target.value)}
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
        disabled={disabled || !value.trim()}
      >
        发送
      </button>
    </div>
  );
}
