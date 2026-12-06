// 操作审计：谁在什么时候做了什么、结果如何。
import { useEffect, useMemo, useState } from "react";

import { PERMISSION_AUDIT } from "../data/permissions";
import { SHOWCASE_ENDPOINTS } from "../showcase";
import ShowcaseNotice from "../components/ShowcaseNotice";
import {
  LIST_PAGE_SIZE,
  ListClear,
  ListEmptyRow,
  ListFooter,
  ListPanel,
  ListSearch,
  ListSelect,
  ListToolbar,
  useDebouncedValue,
} from "../components/ListManager";
import "./permissions.css";

const RESULT_OPTIONS = [
  { value: "ok", label: "成功" },
  { value: "fail", label: "失败" },
];

export default function PermissionAudit() {
  const [keyword, setKeyword] = useState("");
  const appliedKeyword = useDebouncedValue(keyword, 260);
  const [result, setResult] = useState<"" | "ok" | "fail">("");
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => {
    const kw = appliedKeyword.trim().toLowerCase();
    return PERMISSION_AUDIT.filter((entry) => {
      if (result && entry.result !== result) return false;
      if (!kw) return true;
      return [entry.time, entry.operator, entry.action, entry.target, entry.note ?? ""]
        .join(" ")
        .toLowerCase()
        .includes(kw);
    });
  }, [appliedKeyword, result]);

  useEffect(() => {
    setPage(1);
  }, [appliedKeyword, result]);

  const pageCount = Math.max(1, Math.ceil(filtered.length / LIST_PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const rows = filtered.slice(
    (currentPage - 1) * LIST_PAGE_SIZE,
    currentPage * LIST_PAGE_SIZE,
  );

  return (
    <div className="adm-page permissions-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">操作审计</h1>
      </header>

      <ShowcaseNotice text={`审计接口 ${SHOWCASE_ENDPOINTS.audit} 待接入；当前展示的是样例记录，不是线上日志。`} />

      <ListPanel label="操作审计">
        <ListToolbar
          end={
            <ListClear
              active={Boolean(keyword.trim() || result)}
              onClick={() => {
                setKeyword("");
                setResult("");
              }}
            />
          }
        >
          <ListSearch
            value={keyword}
            onChange={setKeyword}
            placeholder="搜操作人 / 动作 / 对象"
            label="按操作人、动作或对象搜索"
          />
          <ListSelect
            value={result}
            onChange={(next) => setResult(next as "" | "ok" | "fail")}
            allLabel="全部结果"
            label="按结果筛选"
            options={RESULT_OPTIONS}
          />
        </ListToolbar>

        <div className="adm-table-wrap">
          <table className="adm-table perm-audit">
            <colgroup>
              <col style={{ width: 116 }} />
              <col style={{ width: 110 }} />
              <col style={{ width: 176 }} />
              <col />
              <col style={{ width: 176 }} />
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
              {rows.map((entry) => (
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
              {rows.length === 0 ? (
                <ListEmptyRow colSpan={5}>没有符合条件的操作记录。</ListEmptyRow>
              ) : null}
            </tbody>
          </table>
        </div>

        <ListFooter
          total={PERMISSION_AUDIT.length}
          filtered={filtered.length}
          page={currentPage}
          pageCount={pageCount}
          pageSize={LIST_PAGE_SIZE}
          onPage={setPage}
        />
      </ListPanel>
    </div>
  );
}
