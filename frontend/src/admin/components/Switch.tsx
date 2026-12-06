// 开关：后台统一的启停控件，文字跟着状态走。
import "./switch.css";

type Props = {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
  /** 保存中：开关置灰、文字改成「保存中…」 */
  busy?: boolean;
  /** 自定义开/关文案；不传就是「启用 / 停用」 */
  onText?: string;
  offText?: string;
};

export default function Switch({
  checked,
  onChange,
  label,
  disabled = false,
  busy = false,
  onText = "启用",
  offText = "停用",
}: Props) {
  return (
    <label className="adm-switch">
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled || busy}
        aria-label={label}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="adm-switch__track" aria-hidden="true">
        <span className="adm-switch__thumb" />
      </span>
      <span className="adm-switch__text">{busy ? "保存中…" : checked ? onText : offText}</span>
    </label>
  );
}
