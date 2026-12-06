// 表单里的「提示卡片」：哪个控件缺东西，就在它下面长出一张小卡说清楚。
// 不做浮层：卡片占自己的一行，把后面的内容顶下去，不会压住别的字。
import type { ReactNode } from "react";

import "./fieldtip.css";

type Props = {
  /** 是否显示 */
  open: boolean;
  /** 卡上的话，一句「请……」 */
  text: string;
  /** danger = 必填没填；info = 一般提醒 */
  tone?: "danger" | "info";
  children: ReactNode;
};

export default function FieldTip({ open, text, tone = "danger", children }: Props) {
  return (
    <span className={`ftip-host${open ? " is-invalid" : ""}`}>
      {children}
      {open ? (
        <span className={`ftip ftip--${tone}`} role="alert">
          <span className="ftip__arrow" aria-hidden="true" />
          <span className="ftip__dot" aria-hidden="true" />
          <span className="ftip__text">{text}</span>
        </span>
      ) : null}
    </span>
  );
}
