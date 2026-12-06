// 右侧抽屉：全站唯一一套结构。
// 位置、宽度、圆角、遮罩、底色、字阶都在 styles/drawers.css，页面只给内容。
// 新抽屉一律用它，不要再手写「遮罩 + 面板 + 头 + 正文 + 底栏」。
import { useEffect, useId, useRef, type ReactNode } from "react";

type Props = {
  /** 关掉它：点遮罩、点关闭按钮、按 Esc 都走这里 */
  onClose: () => void;
  /** 标题 */
  title?: ReactNode;
  /** 标题右侧的标记（条数、状态这类） */
  titleExtra?: ReactNode;
  /** 标题上方的眉标 */
  eyebrow?: ReactNode;
  /** 标题下方的说明，可以传多个 <p> */
  sub?: ReactNode;
  /** 宽档：默认标准 560；评测集、知识库、报告这类多列内容传 "wide" */
  width?: "std" | "wide";
  /** 头部右侧的动作，排在关闭按钮前面 */
  headActions?: ReactNode;
  /** 头与正文之间的固定条（改名、提示这类），不跟着正文滚 */
  subhead?: ReactNode;
  /** 底栏动作区 */
  footer?: ReactNode;
  /** 内容自己画头部和正文时置 true（会话回放这类自带头的组件） */
  headless?: boolean;
  /** 正文通栏：去掉内边距，内容自己铺满、自己滚 */
  flush?: boolean;
  /** 面板额外类名：只给页面内部布局用，不许写外观 */
  className?: string;
  /** 正文额外类名：同上 */
  bodyClassName?: string;
  /** 无障碍名称；标题不是纯文本时用 */
  ariaLabel?: string;
  /** 点遮罩是否关闭，默认 true */
  closeOnMask?: boolean;
  /** 按 Esc 是否关闭，默认 true；页面已有自己的 Esc 分支时传 false */
  closeOnEsc?: boolean;
  children: ReactNode;
};

/** 用条件渲染控制开合：{open ? <Drawer …> : null} */
export default function Drawer({
  onClose,
  title,
  titleExtra,
  eyebrow,
  sub,
  width = "std",
  headActions,
  subhead,
  footer,
  headless = false,
  flush = false,
  className,
  bodyClassName,
  ariaLabel,
  closeOnMask = true,
  closeOnEsc = true,
  children,
}: Props) {
  const panelRef = useRef<HTMLElement | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const titleId = useId();

  // 打开时把焦点收进面板，关掉后还给点开它的那一下
  useEffect(() => {
    openerRef.current = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    return () => openerRef.current?.focus?.();
  }, []);

  useEffect(() => {
    if (!closeOnEsc) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [closeOnEsc, onClose]);

  const bodyClass = ["adm-drawer__body", flush ? "is-flush" : "", bodyClassName ?? ""]
    .filter(Boolean)
    .join(" ");

  return (
    <div className="adm-drawer-root">
      <button
        type="button"
        className="adm-drawer-mask"
        aria-label="关闭"
        tabIndex={-1}
        onClick={closeOnMask ? onClose : undefined}
      />
      <aside
        className={className ? `adm-drawer ${className}` : "adm-drawer"}
        data-width={width === "wide" ? "wide" : undefined}
        role="dialog"
        aria-modal="true"
        aria-label={title ? undefined : ariaLabel}
        aria-labelledby={title ? titleId : undefined}
        ref={panelRef}
        tabIndex={-1}
      >
        {headless ? (
          <>
            {children}
            {footer ? <footer className="adm-drawer__foot">{footer}</footer> : null}
          </>
        ) : (
          <>
            <header className="adm-drawer__head">
              <div className="adm-drawer__titles">
                {eyebrow ? <p className="adm-drawer__eyebrow">{eyebrow}</p> : null}
                {title || titleExtra ? (
                  <div className="adm-drawer__titleline">
                    {title ? (
                      <h2 className="adm-drawer__title" id={titleId}>
                        {title}
                      </h2>
                    ) : null}
                    {titleExtra}
                  </div>
                ) : null}
                {sub ? <div className="adm-drawer__sub">{sub}</div> : null}
              </div>
              <div className="adm-drawer__head-actions">
                {headActions}
                <button
                  type="button"
                  className="adm-drawer__close"
                  aria-label="关闭"
                  onClick={onClose}
                >
                  ×
                </button>
              </div>
            </header>
            {subhead ? <div className="adm-drawer__subhead">{subhead}</div> : null}
            <div className={bodyClass}>{children}</div>
            {footer ? <footer className="adm-drawer__foot">{footer}</footer> : null}
          </>
        )}
      </aside>
    </div>
  );
}
