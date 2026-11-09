// 操作审计（独立页）：谁在什么时候做了什么、结果如何。
import { useMemo, useState } from "react";

import { PERMISSION_AUDIT } from "../data/permissions";
import "./permissions.css";

const AUDIT_PAGE_SIZE = 12;

export default function PermissionAudit() {
  const [auditPage, setAuditPage] = useState(1);
  const auditPageCount = Math.max(1, Math.ceil(PERMISSION_AUDIT.length / AUDIT_PAGE_SIZE));
  const currentAuditPage = Math.min(auditPage, auditPageCount);
  const auditRows = useMemo(() => {
    const start = (currentAuditPage - 1) * AUDIT_PAGE_SIZE;
    return PERMISSION_AUDIT.slice(start, start + AUDIT_PAGE_SIZE);
  }, [currentAuditPage]);

  return (
    <div className="adm-page permissions-page">
      <header className="adm-page-head">
        <h1 className="adm-page-title">操作审计</h1>
        <span className="adm-page-sub">谁在什么时候改了什么、结果如何</span>
      </header>

      <section className="perm-panel" aria-label="操作审计">
        <div className="adm-table-wrap">
          <table className="adm-table perm-audit">
            <colgroup>
              <col style={{ width: 116 }} />
              <col style={{ width: 96 }} />
              <col style={{ width: 148 }} />
              <col />
              <col style={{ width: 220 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">操作人</th>
                <th scope="col">动作</th>
                <th scope="col">对象</th>
                <th scope="col" className="num">
                  结果
                </th>
              </tr>
            </thead>
            <tbody>
              {auditRows.map((entry) => (
                <tr
                  key={`${entry.time}-${entry.operator}-${entry.action}`}
                  className={entry.result === "fail" ? "perm-audit-row--fail" : undefined}
                >
                  <td className="perm-audit-time">{entry.time}</td>
                  <td>{entry.operator}</td>
                  <td>{entry.action}</td>
                  <td className="perm-audit-target">{entry.target}</td>
                  <td className="num">
                    <span
                      className={
                        entry.result === "fail" ? "adm-state adm-state--bad" : "adm-state adm-state--ok"
                      }
                    >
                      <i className="adm-state__dot" />
                      {entry.result === "fail" ? "失败" : "成功"}
                    </span>
                    {entry.note ? <span className="perm-audit-note"> · {entry.note}</span> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="perm-pager">
          <span className="perm-pager__info">
            共 {PERMISSION_AUDIT.length} 条 · 每页 {AUDIT_PAGE_SIZE} 条
          </span>
          <div className="perm-pager__btns">
            <button
              type="button"
              className="perm-pager__nav"
              disabled={currentAuditPage === 1}
              onClick={() => setAuditPage(currentAuditPage - 1)}
            >
              上一页
            </button>
            {Array.from({ length: auditPageCount }, (_, i) => i + 1).map((num) => (
              <button
                key={num}
                type="button"
                className={num === currentAuditPage ? "perm-pager__num is-active" : "perm-pager__num"}
                aria-current={num === currentAuditPage ? "page" : undefined}
                onClick={() => setAuditPage(num)}
              >
                {num}
              </button>
            ))}
            <button
              type="button"
              className="perm-pager__nav"
              disabled={currentAuditPage === auditPageCount}
              onClick={() => setAuditPage(currentAuditPage + 1)}
            >
              下一页
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
