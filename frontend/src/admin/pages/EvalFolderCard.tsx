import type { DragEvent, ReactNode } from "react";

export type EvalFolderTone = "standard" | "regression" | "adversarial";

type Props = {
  title: string;
  description?: string;
  meta: string;
  active?: boolean;
  /** 选择器里的“已勾选”，和评测集页“正在打开”的 active 分开，反馈更明确 */
  picked?: boolean;
  icon?: boolean;
  tone?: EvalFolderTone;
  badge?: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  draggable?: boolean;
  onDragStart?: (event: DragEvent<HTMLButtonElement>) => void;
  ariaCurrent?: boolean;
};

/** 评测集页与发布抽屉共用的一张文件夹卡，尺寸和层级保持一致。 */
export default function EvalFolderCard({
  title,
  description,
  meta,
  active = false,
  picked = false,
  icon = true,
  tone,
  badge,
  onClick,
  disabled = false,
  draggable = false,
  onDragStart,
  ariaCurrent = false,
}: Props) {
  const toneClass =
    tone === "standard"
      ? " evs-folder--flag evs-folder--std"
      : tone === "regression"
        ? " evs-folder--flag evs-folder--reg"
        : tone === "adversarial"
          ? " evs-folder--flag evs-folder--adv"
          : "";
  return (
    <button
      type="button"
      className={`evs-folder${toneClass}${active ? " is-active" : ""}${picked ? " is-picked" : ""}`}
      aria-pressed={onClick ? picked : undefined}
      aria-current={ariaCurrent ? "true" : undefined}
      disabled={disabled}
      draggable={draggable}
      onDragStart={onDragStart}
      onClick={onClick}
    >
      {icon ? <span className="evs-folder__icon" aria-hidden="true" /> : null}
      {picked ? (
        <span className="evs-folder__check" aria-hidden="true">
          ✓
        </span>
      ) : null}
      <span className="evs-folder__name">
        {title}
        {badge ? <span className="evs-folder__badge">{badge}</span> : null}
      </span>
      {description ? <span className="evs-folder__desc">{description}</span> : null}
      <span className="evs-folder__meta">{meta}</span>
    </button>
  );
}
