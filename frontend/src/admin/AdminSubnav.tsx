import { Link, useLocation } from "react-router-dom";
import { ADMIN_SUBS } from "./subs";

/** 页内子导航：LLM 节点 / 资源与工具 / 评测中心 / 评测集 / 版本与发布 */
export default function AdminSubnav() {
  const { pathname } = useLocation();
  const current = ADMIN_SUBS.find((s) =>
    s.routes.some((r) => pathname === r || pathname.startsWith(`${r}/`)),
  );
  if (!current) return null;

  return (
    <nav className="adm-subnav" aria-label="后台模块">
      {ADMIN_SUBS.map((s) => (
        <Link
          key={s.key}
          className={`adm-subnav__link${current?.key === s.key ? " is-active" : ""}`}
          to={s.path}
        >
          {s.label}
        </Link>
      ))}
    </nav>
  );
}

/** 二级页签（LLM 节点四节点、资源与工具四类、评测中心|评测集） */
export function AdminSubtabs() {
  const { pathname } = useLocation();
  const current = ADMIN_SUBS.find((s) =>
    s.tabs?.some((t) => pathname === t.path || pathname.startsWith(`${t.path}/`)),
  );
  if (!current?.tabs) return null;

  return (
    <nav className="adm-subtabs" aria-label={`${current.label}子页`}>
      {current.tabs.map((t) => (
        <Link
          key={t.key}
          className={`adm-subtabs__link${
            pathname === t.path || pathname.startsWith(`${t.path}/`) ? " is-active" : ""
          }`}
          to={t.path}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
