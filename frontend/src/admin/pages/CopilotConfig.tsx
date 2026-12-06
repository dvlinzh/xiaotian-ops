// Copilot 配置：开发者管全局，客服管自己。
// Copilot 没有自己的提示词版本，始终跟随线上 think / respond；
// 这一页只配置「怎么交付」和「怎么预览 / 评测」。
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { getToken } from "../../api";
import { Skeleton } from "../../components/ui/Skeleton";
import Drawer from "../components/Drawer";
import Switch from "../components/Switch";
import "./copilot-config.css";

type PreviewState = "generating" | "ready" | "error";

type CopilotConfig = {
  enabled: boolean;
  /** 1–3 条；默认 2（1 条动作 + 1 条回复） */
  suggestion_limit: number;
  show_evidence_link: boolean;
};

type CopilotOverview = {
  config: CopilotConfig;
  personal_enabled: boolean;
  effective_enabled: boolean;
  /** 只读展示：始终跟随线上 think / respond */
  online: { think: string; respond: string };
  can_manage: boolean;
};

async function copilotRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers ?? {});
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`/api${path}`, { ...init, headers });
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new Error(typeof detail === "string" ? detail : response.statusText || "请求失败");
  }
  return data as T;
}

const SAMPLE = {
  orderNo: "8790",
  product: "博物馆特展票",
  action:
    "先查订单 8790 的退款规则和手续费；这单距开演 35 天，重点确认是否适用 30% 档。",
  reply:
    "您好，订单 8790 的博物馆特展票还在可退时间内。按当前退款规则，需收取 30% 手续费，预计可退 ¥61.60。确认后我帮您提交退款申请，资金原路退回。",
  replyAlt:
    "您好，这单可以申请退款。按规则会收取 30% 手续费，实际可退约 ¥61.60；您确认的话，我这边先帮您登记申请。",
  evidence: [
    {
      title: "退款规则 v2026-09 › 3.2 退票手续费",
      source: "知识库 / 退款规则 / 3.2",
      updated: "2026-09-18",
      snippet:
        "距开演 30 天以上申请退票，收取票面金额 30% 手续费；退款金额按实付金额扣除手续费后原路退回。",
      highlight: "收取票面金额 30% 手续费",
    },
    {
      title: "客服作业规范 v2.4 › 2.1 退款申请",
      source: "知识库 / 客服作业规范 / 2.1",
      updated: "2026-10-02",
      snippet:
        "客服可代顾客登记退款申请，但不得直接操作资金；提交前需向顾客说明手续费、到账时间和不可逆风险。",
      highlight: "不得直接操作资金",
    },
  ],
};

function stateLabel(state: PreviewState): string {
  if (state === "generating") return "正在生成";
  if (state === "error") return "生成失败";
  return "已生成";
}

function SkeletonLine({ width }: { width: string }) {
  return <span className="cop-skel-line" style={{ width }} />;
}

function SuggestionCard({
  config,
  previewState,
  adopted,
  ignored,
  onAdopt,
  onIgnore,
  onRegenerate,
  onOpenEvidence,
}: {
  config: CopilotConfig;
  previewState: PreviewState;
  adopted: boolean;
  ignored: boolean;
  onAdopt: () => void;
  onIgnore: () => void;
  onRegenerate: () => void;
  onOpenEvidence: () => void;
}) {
  const showAction = config.suggestion_limit >= 2;
  const replyCount = config.suggestion_limit === 3 ? 2 : 1;

  return (
    <section className={`cop-card is-${previewState}`} aria-live="polite">
      <header className="cop-card__head">
        <div className="cop-card__title">
          <span className={`cop-dot is-${previewState}`} aria-hidden="true" />
          <span>Copilot 建议</span>
          <span className="cop-card__state">{stateLabel(previewState)}</span>
        </div>
        <span className="cop-card__badge">未发送</span>
      </header>

      {previewState === "generating" ? (
        <div className="cop-generating">
          <div className="cop-card__thinking">
            <span className="cop-thinking-dot" aria-hidden="true" />
            正在判断下一步，先看订单和退款规则…
          </div>
          {showAction ? (
            <div className="cop-section">
              <div className="cop-label">建议动作</div>
              <div className="cop-skel-stack">
                <SkeletonLine width="94%" />
                <SkeletonLine width="71%" />
              </div>
            </div>
          ) : null}
          <div className="cop-section">
            <div className="cop-label">建议回复</div>
            <div className="cop-skel-stack">
              <SkeletonLine width="96%" />
              <SkeletonLine width="88%" />
              <SkeletonLine width="52%" />
            </div>
          </div>
          <div className="cop-evidence-line">
            <span className="cop-skel-line cop-skel-line--short" />
          </div>
        </div>
      ) : previewState === "error" ? (
        <div className="cop-error">
          <div className="cop-error__title">这次没生成出来</div>
          <p>建议生成超时，人工可以直接回复，或者重试一次。</p>
          <button type="button" className="adm-btn" onClick={onRegenerate}>
            重试
          </button>
        </div>
      ) : ignored ? (
        <div className="cop-ignored">
          <div className="cop-error__title">已忽略这组建议</div>
          <p>输入框没有被占用，你可以直接手写回复。</p>
          <button type="button" className="adm-btn" onClick={onRegenerate}>
            重新生成
          </button>
        </div>
      ) : (
        <>
          {showAction ? (
            <div className="cop-section">
              <div className="cop-label">
                建议动作 <span className="cop-label__meta">来自 think</span>
              </div>
              <p className="cop-action">{SAMPLE.action}</p>
            </div>
          ) : null}

          <div className="cop-section">
            <div className="cop-label">
              建议回复 <span className="cop-label__meta">来自 respond · 未发送</span>
            </div>
            <p className="cop-reply">{SAMPLE.reply}</p>
            {replyCount === 2 ? <p className="cop-reply cop-reply--alt">{SAMPLE.replyAlt}</p> : null}
          </div>

          <div className="cop-evidence-line">
            <span className="cop-evidence-count">依据 {SAMPLE.evidence.length} 条</span>
            {config.show_evidence_link ? (
              <button type="button" className="cop-link" onClick={onOpenEvidence}>
                查看原文
              </button>
            ) : (
              <span className="cop-evidence-muted">原文入口已关闭</span>
            )}
          </div>

          <footer className="cop-card__foot">
            <span className="cop-card__hint">
              {adopted ? "已填入输入框，确认后再发送" : "点击采用只填入输入框，不会自动发送"}
            </span>
            <div className="cop-card__actions">
              <button type="button" className="cop-text-btn" onClick={onIgnore}>
                忽略
              </button>
              <button type="button" className="cop-text-btn" onClick={onRegenerate}>
                换一组
              </button>
              <button type="button" className="adm-btn adm-btn--primary" onClick={onAdopt}>
                {adopted ? "已采用" : "采用"}
              </button>
            </div>
          </footer>
        </>
      )}
    </section>
  );
}

export default function CopilotConfigPage() {
  const navigate = useNavigate();
  const [overview, setOverview] = useState<CopilotOverview | null>(null);
  const [config, setConfig] = useState<CopilotConfig | null>(null);
  const [personal, setPersonal] = useState(true);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState<"global" | "personal" | "config" | "">("");
  const [error, setError] = useState("");
  const [previewState, setPreviewState] = useState<PreviewState>("ready");
  const [adopted, setAdopted] = useState(false);
  const [ignored, setIgnored] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const timerRef = useRef<number | null>(null);

  const applyOverview = useCallback((data: CopilotOverview) => {
    setOverview(data);
    setConfig(data.config);
    setPersonal(data.personal_enabled);
  }, []);

  useEffect(() => {
    let alive = true;
    copilotRequest<CopilotOverview>("/copilot/overview")
      .then((data) => {
        if (!alive) return;
        applyOverview(data);
      })
      .catch((err) => {
        if (!alive) return;
        setError(err instanceof Error ? err.message : "读取 Copilot 配置失败");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [applyOverview]);

  useEffect(
    () => () => {
      if (timerRef.current) window.clearTimeout(timerRef.current);
    },
    [],
  );

  const regenerate = useCallback(() => {
    setAdopted(false);
    setIgnored(false);
    setEvidenceOpen(false);
    setPreviewState("generating");
    if (timerRef.current) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setPreviewState("ready"), 1500);
  }, []);

  const saveConfig = useCallback(
    async (patch: Partial<CopilotConfig>) => {
      if (!config || !overview?.can_manage) return;
      const next = { ...config, ...patch };
      setConfig(next);
      setSaving("config");
      setError("");
      try {
        const data = await copilotRequest<CopilotOverview>("/copilot/config", {
          method: "PUT",
          body: JSON.stringify(next),
        });
        applyOverview(data);
        regenerate();
      } catch (err) {
        setConfig(config);
        setError(err instanceof Error ? err.message : "保存 Copilot 配置失败");
      } finally {
        setSaving("");
      }
    },
    [applyOverview, config, overview?.can_manage, regenerate],
  );

  const toggleGlobal = useCallback(
    async (checked: boolean) => {
      if (!config) return;
      setSaving("global");
      setError("");
      try {
        const data = await copilotRequest<CopilotOverview>("/copilot/config", {
          method: "PUT",
          body: JSON.stringify({ ...config, enabled: checked }),
        });
        applyOverview(data);
      } catch (err) {
        setError(err instanceof Error ? err.message : "保存全局开关失败");
      } finally {
        setSaving("");
      }
    },
    [applyOverview, config],
  );

  const togglePersonal = useCallback(
    async (checked: boolean) => {
      setPersonal(checked);
      setSaving("personal");
      setError("");
      try {
        const data = await copilotRequest<CopilotOverview>("/copilot/preference", {
          method: "PUT",
          body: JSON.stringify({ enabled: checked }),
        });
        applyOverview(data);
      } catch (err) {
        setPersonal(!checked);
        setError(err instanceof Error ? err.message : "保存个人开关失败");
      } finally {
        setSaving("");
      }
    },
    [applyOverview],
  );

  if (loading || !overview || !config) {
    return (
      <div className="cop-page">
        <div className="cop-loading">
          <Skeleton h={92} />
          <Skeleton h={280} />
        </div>
      </div>
    );
  }

  const canManage = overview.can_manage;
  const globalOn = config.enabled;
  const effectiveOn = globalOn && personal;

  return (
    <div className="cop-page">
      <section className="cop-status-grid" aria-label="Copilot 状态">
        <article className="cop-status-card">
          <div className="cop-status-card__top">
            <div>
              <h2>全局开关</h2>
              <p>{canManage ? "只有开发者能改；关闭后所有人不可用" : "只有开发者能改"}</p>
            </div>
            <Switch
              checked={globalOn}
              onChange={(next) => void toggleGlobal(next)}
              label="全局 Copilot 开关"
              disabled={!canManage}
              busy={saving === "global"}
              onText="开启"
              offText="关闭"
            />
          </div>
          <div className={`cop-state-line ${globalOn ? "is-on" : "is-off"}`}>
            <span className="cop-state-line__dot" />
            {globalOn ? "线上可用" : "线上已停用，Agent 主链不受影响"}
          </div>
        </article>

        <article className="cop-status-card">
          <div className="cop-status-card__top">
            <div>
              <h2>我的 Copilot</h2>
              <p>默认开启；只影响自己，不影响别人</p>
            </div>
            <Switch
              checked={personal}
              onChange={(next) => void togglePersonal(next)}
              label="个人 Copilot 开关"
              disabled={!globalOn || saving === "personal"}
              busy={saving === "personal"}
              onText="开启"
              offText="关闭"
            />
          </div>
          <div className={`cop-state-line ${effectiveOn ? "is-on" : "is-off"}`}>
            <span className="cop-state-line__dot" />
            {effectiveOn ? "我这边可以使用" : globalOn ? "我已关闭" : "管理员已关闭"}
          </div>
        </article>

        <article className="cop-status-card">
          <div className="cop-status-card__top">
            <div>
              <h2>跟随线上</h2>
              <p>Copilot 没有自己的提示词和版本</p>
            </div>
            <span className="cop-static-badge">自动跟随</span>
          </div>
          <div className="cop-version-line">
            <span>{overview.online.think}</span>
            <span className="cop-version-sep">+</span>
            <span>{overview.online.respond}</span>
          </div>
        </article>
      </section>

      <div className="cop-grid">
        <aside className="cop-controls">
          <section className="cop-panel">
            <div className="cop-panel__head">
              <h2>交付参数</h2>
              <span>改完立即生效</span>
            </div>

            <div className="cop-field">
              <div className="cop-field__label">
                <span>建议条数</span>
                <small>{config.suggestion_limit === 1 ? "只给回复" : config.suggestion_limit === 2 ? "1 动作 + 1 回复" : "1 动作 + 2 回复"}</small>
              </div>
              <div className="cop-segmented" role="group" aria-label="建议条数">
                {[1, 2, 3].map((value) => (
                  <button
                    key={value}
                    type="button"
                    className={config.suggestion_limit === value ? "is-active" : ""}
                    disabled={!canManage || saving === "config"}
                    onClick={() => void saveConfig({ suggestion_limit: value })}
                  >
                    {value} 条
                  </button>
                ))}
              </div>
            </div>

            <div className="cop-field cop-field--row">
              <div className="cop-field__label">
                <span>查看原文入口</span>
                <small>依据始终返回，这里只控制入口</small>
              </div>
              <Switch
                checked={config.show_evidence_link}
                onChange={(next) => void saveConfig({ show_evidence_link: next })}
                label="显示查看原文入口"
                disabled={!canManage || saving === "config"}
                busy={saving === "config"}
                onText="显示"
                offText="隐藏"
              />
            </div>

            <div className="cop-note">
              <strong>不会自动发送。</strong>
              采用后只填入输入框，人工确认后再发。
            </div>
          </section>

          <section className="cop-panel">
            <div className="cop-panel__head">
              <h2>卡内状态</h2>
              <span>生成中先用骨架屏</span>
            </div>
            <div className="cop-state-switch" role="group" aria-label="预览状态">
              <button
                type="button"
                className={previewState === "generating" ? "is-active" : ""}
                onClick={() => {
                  if (timerRef.current) window.clearTimeout(timerRef.current);
                  setPreviewState("generating");
                }}
              >
                生成中
              </button>
              <button
                type="button"
                className={previewState === "ready" ? "is-active" : ""}
                onClick={() => setPreviewState("ready")}
              >
                已完成
              </button>
              <button
                type="button"
                className={previewState === "error" ? "is-active" : ""}
                onClick={() => setPreviewState("error")}
              >
                失败
              </button>
            </div>
            <p className="cop-footnote">生成中不做假流式：文字行用骨架屏闪烁，完成后整块出现。</p>
          </section>

          <section className="cop-panel">
            <div className="cop-panel__head">
              <h2>评测</h2>
              <span>复用现有评测集</span>
            </div>
            <p className="cop-copy">
              Copilot 单独看动作建议、回复可采纳度、依据覆盖和越权发送；用例仍从同一套评测集里选。
            </p>
            <div className="cop-inline-actions">
              <button
                type="button"
                className="adm-btn"
                onClick={() => navigate("/admin/developer/evalset")}
              >
                打开评测集
              </button>
              <button
                type="button"
                className="cop-text-btn"
                onClick={() => navigate("/admin/developer/runs")}
              >
                运行记录
              </button>
            </div>
          </section>
        </aside>

        <main className="cop-preview">
          <div className="cop-preview__head">
            <div>
              <h2>组合预览</h2>
              <p>动作建议 + 建议回复 + 依据；这是客服接管后看到的卡片。</p>
            </div>
            <button type="button" className="adm-btn" onClick={regenerate}>
              重新生成
            </button>
          </div>

          <div className="cop-preview__stage">
            <div className="cop-context">
              <span className="cop-context__customer">顾客 · 陈女士</span>
              <span className="cop-context__order">订单 {SAMPLE.orderNo}</span>
              <span className="cop-context__product">{SAMPLE.product} · 1 张</span>
            </div>

            <SuggestionCard
              config={config}
              previewState={previewState}
              adopted={adopted}
              ignored={ignored}
              onAdopt={() => setAdopted(true)}
              onIgnore={() => setIgnored(true)}
              onRegenerate={regenerate}
              onOpenEvidence={() => setEvidenceOpen(true)}
            />

            <div className="cop-composer-preview" aria-hidden="true">
              <span>回复陈女士…</span>
              <span className="cop-composer-preview__send">↑</span>
            </div>
          </div>

          {error ? <div className="cop-error-bar">{error}</div> : null}
        </main>
      </div>

      {evidenceOpen ? (
        <Drawer
          title="依据原文"
          eyebrow={`订单 ${SAMPLE.orderNo} · ${SAMPLE.product}`}
          sub="只放命中的原文和出处；关键句用黄色标出。"
          onClose={() => setEvidenceOpen(false)}
          width="std"
        >
          <div className="cop-evidence-list">
            {SAMPLE.evidence.map((item) => (
              <article className="cop-evidence-card" key={item.title}>
                <div className="cop-evidence-card__head">
                  <h3>{item.title}</h3>
                  <span>{item.updated}</span>
                </div>
                <p className="cop-evidence-card__source">{item.source}</p>
                <p className="cop-evidence-card__text">
                  {item.snippet.split(item.highlight)[0]}
                  <mark>{item.highlight}</mark>
                  {item.snippet.split(item.highlight)[1] ?? ""}
                </p>
              </article>
            ))}
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}
