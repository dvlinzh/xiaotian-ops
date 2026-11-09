// 运营中心 · 版本与发布：线上状态、版本清单、发布、对比数据、发布记录（平铺工作台）。
import { useState } from "react";
import {
  RELEASE_CHECKS,
  RELEASE_COMPARE,
  RELEASE_COMPARE_META,
  RELEASE_LOG,
  RELEASE_PUBLISH,
  RELEASE_STATUS,
  RELEASE_VERSIONS,
} from "../data/release";
import "./release.css";

export default function Release() {
  const [mode, setMode] = useState(RELEASE_PUBLISH.defaultMode);
  const [note, setNote] = useState(RELEASE_PUBLISH.note);
  const passed = RELEASE_CHECKS.every((check) => check.status === "通过");

  const scrollToLog = () => {
    document.getElementById("rel-log")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  return (
    <div className="adm-page rel-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">版本与发布</h1>
        <div className="adm-page-actions">
          <button className="adm-btn adm-btn--sm" type="button" onClick={scrollToLog}>
            发布记录
          </button>
        </div>
      </div>

      <section className="rel-panel rel-live" aria-label="当前线上状态">
        <span className="adm-state adm-state--ok">
          <i className="adm-state__dot" />
          {RELEASE_STATUS.state}
        </span>
        <span className="rel-live__ver">
          Agent <b>{RELEASE_STATUS.agentVersion}</b>
        </span>
        <span className="rel-live__sep" aria-hidden="true">·</span>
        <span className="rel-live__meta">{RELEASE_STATUS.prompts}</span>
        <span className="rel-live__sep" aria-hidden="true">·</span>
        <span className="rel-live__meta">
          模型 <b>{RELEASE_STATUS.model}</b>
        </span>
        <span className="rel-live__sep" aria-hidden="true">·</span>
        <span className="rel-live__meta">{RELEASE_STATUS.publishedAt} 发布</span>
        <span className="rel-live__spacer" />
        <button className="adm-btn adm-btn--sm" type="button">
          回滚到上一版
        </button>
      </section>

      <div className="rel-main">
        <section className="rel-panel rel-inventory" aria-label="版本清单">
          <div className="rel-panel__head">
            <h2 className="rel-panel__title">版本清单</h2>
            <span className="rel-panel__hint">按最近更新时间</span>
          </div>
          <table className="rel-table">
            <thead>
              <tr>
                <th scope="col">资产</th>
                <th scope="col">当前版本</th>
                <th scope="col">更新时间</th>
                <th scope="col">状态</th>
                <th scope="col" className="rel-table__ops-head">操作</th>
              </tr>
            </thead>
            <tbody>
              {RELEASE_VERSIONS.map((item) => (
                <tr key={`${item.asset}-${item.version}`}>
                  <td>{item.asset}</td>
                  <td className="rel-mono">{item.version}</td>
                  <td className="rel-dim rel-num">{item.updatedAt}</td>
                  <td>
                    <span className={`adm-state adm-state--${item.tone}`}>
                      <i className="adm-state__dot" />
                      {item.status}
                    </span>
                  </td>
                  <td className="rel-table__ops">
                    {item.actions.map((action) => (
                      <button className="rel-link" key={action} type="button">
                        {action}
                      </button>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="rel-panel rel-publish" aria-label="发布">
          <div className="rel-panel__head">
            <h2 className="rel-panel__title">发布</h2>
            <span className={`adm-state adm-state--${passed ? "ok" : "bad"}`}>
              <i className="adm-state__dot" />
              {passed ? "发布检查通过" : "发布检查未通过"}
            </span>
          </div>

          <div className="rel-field">
            <span className="rel-field__label">候选版本</span>
            <span className="rel-field__value">{RELEASE_PUBLISH.candidate}</span>
          </div>

          <div className="rel-field">
            <span className="rel-field__label">发布方式</span>
            <div className="rel-seg" role="group" aria-label="发布方式">
              {RELEASE_PUBLISH.modes.map((item) => (
                <button
                  className={`rel-seg__item${item === mode ? " is-active" : ""}`}
                  key={item}
                  type="button"
                  onClick={() => setMode(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </div>

          <label className="rel-field rel-field--stack">
            <span className="rel-field__label">发布说明</span>
            <input
              className="adm-input rel-field__input"
              type="text"
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>

          <ul className="rel-checks">
            {RELEASE_CHECKS.map((check) => (
              <li className="rel-check" key={check.label}>
                <span className="rel-check__label">{check.label}</span>
                <span className="rel-num rel-check__value">{check.value}</span>
                <span className={`adm-state adm-state--${check.tone}`}>
                  <i className="adm-state__dot" />
                  {check.status}
                </span>
              </li>
            ))}
          </ul>

          <div className="rel-publish__foot">
            <button
              className="adm-btn adm-btn--sm adm-btn--primary"
              type="button"
              disabled={!passed}
              title={passed ? RELEASE_PUBLISH.passHint : RELEASE_PUBLISH.failedHint}
            >
              发布到线上
            </button>
            <button className="adm-btn adm-btn--sm" type="button">
              发布检查
            </button>
            <span className="rel-publish__hint">
              {passed ? RELEASE_PUBLISH.passHint : RELEASE_PUBLISH.failedHint}
            </span>
          </div>
        </section>
      </div>

      <section className="rel-panel rel-compare" aria-label="对比数据">
        <div className="rel-panel__head">
          <h2 className="rel-panel__title">对比数据</h2>
          <span className="rel-panel__hint">{RELEASE_COMPARE_META.hint}</span>
        </div>
        <div className="rel-compare__grid">
          {RELEASE_COMPARE.map((row) => (
            <div className="rel-metric" key={row.name}>
              <div className="rel-metric__head">
                <span>{row.name}</span>
                <span className={`rel-num rel-delta rel-delta--${row.tone}`}>{row.delta}</span>
              </div>
              <div className="rel-metric__row">
                <span className="rel-metric__tag">灰测</span>
                <span className="rel-bar">
                  <span style={{ width: `${row.gray.barPct}%` }} />
                </span>
                <b className="rel-num">{row.gray.value}</b>
              </div>
              <div className="rel-metric__row">
                <span className="rel-metric__tag">线上</span>
                <span className="rel-bar rel-bar--live">
                  <span style={{ width: `${row.live.barPct}%` }} />
                </span>
                <b className="rel-num">{row.live.value}</b>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="rel-panel rel-log" id="rel-log" aria-label="发布记录">
        <div className="rel-panel__head">
          <h2 className="rel-panel__title">发布记录</h2>
          <span className="rel-panel__hint">最近 {RELEASE_LOG.length} 条</span>
        </div>
        <table className="rel-table">
          <thead>
            <tr>
              <th scope="col">版本</th>
              <th scope="col">方式</th>
              <th scope="col">操作人</th>
              <th scope="col">时间</th>
              <th scope="col">状态</th>
            </tr>
          </thead>
          <tbody>
            {RELEASE_LOG.map((item) => (
              <tr key={`${item.version}-${item.time}`}>
                <td className="rel-mono">{item.version}</td>
                <td>{item.mode}</td>
                <td>{item.owner}</td>
                <td className="rel-dim rel-num">{item.time}</td>
                <td>
                  <span className={`adm-state adm-state--${item.tone}`}>
                    <i className="adm-state__dot" />
                    {item.status}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
