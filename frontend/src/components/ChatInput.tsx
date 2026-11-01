import { useRef, useState } from "react";

const DEFAULT_ACCEPT = "image/jpeg,image/png,image/webp,image/gif,application/pdf";

interface Props {
  onSend: (text: string) => Promise<void>;
  onPickFile?: (file: File) => void;
  /** 可上传的材料类型，默认图片 + PDF。 */
  accept?: string;
  disabled?: boolean;
  fileDisabled?: boolean;
  /** 传入即受控（演示模式自动填词）；不传时组件自己维护输入内容。 */
  text?: string;
  onTextChange?: (text: string) => void;
  readOnly?: boolean;
}

export default function ChatInput({
  onSend,
  onPickFile,
  accept = DEFAULT_ACCEPT,
  disabled,
  fileDisabled,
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
      {onPickFile ? (
        <>
          <input
            ref={fileRef}
            type="file"
            accept={accept}
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) onPickFile(file);
              event.target.value = "";
            }}
          />
          <button
            type="button"
            className="ghost-button"
            onClick={() => fileRef.current?.click()}
            disabled={disabled || fileDisabled}
            aria-label="上传证明材料"
            title={fileDisabled ? "请先发送文字消息重新开启会话" : "上传证明材料（图片或 PDF）"}
          >
            材料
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
