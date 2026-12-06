// 开发者后台 · 线上生效配置：只留版本号与更新时间，一眼知道线上跑的是哪一版。
import type { RagOverview } from "../../types";
import { LLM_NODES, NODE_TAB_NAMES, promptVersionLabel } from "../data/configmodel";

export type PromptVersionInfo = {
  version: string;
  at: string | null;
  /** 还没发布过，线上用的是代码基线 */
  code?: boolean;
};
export type PromptVersionMap = Record<string, PromptVersionInfo>;

const dash = "—";

/** 后端给的是无时区的 UTC 串，补 Z 再按本地时间显示 */
function fmtTime(raw: string | null | undefined): string {
  if (!raw) return "";
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(raw);
  const at = new Date(hasZone ? raw : `${raw}Z`);
  if (Number.isNaN(at.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

function Stamp({ version, at }: { version: string; at: string | null }) {
  const base = version === "代码基线" || version === "代码默认";
  return (
    <b
      className={`dev-live__ver${base ? " dev-live__ver--base" : ""}`}
      title={base ? "随代码发布" : `${fmtTime(at) || dash} 更新`}
    >
      {version}
    </b>
  );
}

export function DeveloperLiveConfig({
  overview,
  promptVersions,
  promptNote,
  exampleStats,
  retrievalOnlineId,
}: {
  overview: RagOverview | null;
  promptVersions: PromptVersionMap | null;
  promptNote: string;
  /** 标准集 / 回归集 / 对抗集各多少条用例 */
  exampleStats: { standard: number; regression: number; adversarial: number } | null;
  /** 在线检索版本的 id，和检索参数页用的是同一套编号 */
  retrievalOnlineId: number | null;
}) {
  const meta = overview?.meta ?? null;

  return (
    <section className="dev-live" aria-label="线上生效配置">
      <span className="dev-live__label">线上生效配置</span>
      <ul className="dev-live__items">
        <li className="dev-live__item">
          <span className="dev-live__name">检索参数</span>
          <Stamp
            version={retrievalOnlineId ? `v${retrievalOnlineId}` : "代码默认"}
            at={meta?.retrieval_updated_at ?? null}
          />
        </li>
        <li className="dev-live__item">
          <span className="dev-live__name">切片方案</span>
          <Stamp
            version={meta && meta.chunk_version > 0 ? `v${meta.chunk_version}` : "代码默认"}
            at={meta?.chunk_updated_at ?? null}
          />
        </li>
        <li className="dev-live__item dev-live__item--prompts">
          <span className="dev-live__name">提示词</span>
          {promptNote ? (
            <span className="dev-live__time">{promptNote}</span>
          ) : (
            <span className="dev-live__prompts">
              {LLM_NODES.map((node) => {
                const info = promptVersions?.[node.key] ?? null;
                const base = !info || info.code || info.version === "代码基线";
                return (
                  <span
                    key={node.key}
                    className="dev-live__prompt"
                    title={base ? "随代码发布" : `${fmtTime(info?.at) || dash} 更新`}
                  >
                    <em>{NODE_TAB_NAMES[node.key] ?? node.name}</em>
                    <b className={`dev-live__ver${base ? " dev-live__ver--base" : ""}`}>
                      {info?.version ? promptVersionLabel(info.version) : "—"}
                    </b>
                  </span>
                );
              })}
            </span>
          )}
        </li>
        <li className="dev-live__item">
          <span className="dev-live__name">标准集</span>
          <b className="dev-live__ver">{exampleStats ? `${exampleStats.standard} 条` : dash}</b>
        </li>
        <li className="dev-live__item">
          <span className="dev-live__name">回归集</span>
          <b className="dev-live__ver">{exampleStats ? `${exampleStats.regression} 条` : dash}</b>
        </li>
        <li className="dev-live__item">
          <span className="dev-live__name">对抗集</span>
          <b className="dev-live__ver">{exampleStats ? `${exampleStats.adversarial} 条` : dash}</b>
        </li>
      </ul>
    </section>
  );
}
