import { useCallback, useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";

import { api, getToken, loadUser, saveAuth } from "../../api";
import { PanelSkeleton } from "../../components/ui/Skeleton";
import type { RagOverview } from "../../types";
import { LLM_NODES } from "../data/configmodel";
import { canEditPath, levelOf } from "../page-roles";
import { ChunkManagerPanel } from "./ChunkManagerPanel";
import CopilotConfigPage from "./CopilotConfig";
import EvalSet from "./EvalSet";
import { DeveloperLiveConfig, type PromptVersionMap } from "./DeveloperLiveConfig";
import DeveloperModelConfig from "./DeveloperModelConfig";
import DeveloperPrompts from "./DeveloperPrompts";
import ReleaseManager from "./ReleaseManager";
import { RetrievalDebugPanel } from "./RetrievalDebugPanel";
import SkillManager from "./SkillManager";
import "./developer-console.css";

type TabKey = "skills" | "release" | "retrieval" | "chunks" | "prompts" | "model" | "copilot" | "evalset" | "runs";

/** 页签清单：每个页签现在是二级导航里的一页，顺序即导航顺序。 */
const TAB_META: { key: TabKey; label: string }[] = [
  { key: "skills", label: "Skill 管理" },
  { key: "release", label: "发布管理" },
  { key: "retrieval", label: "检索策略" },
  { key: "chunks", label: "切片管理" },
  { key: "prompts", label: "提示词配置" },
  { key: "model", label: "模型配置" },
  { key: "copilot", label: "Copilot 配置" },
  { key: "evalset", label: "评测集" },
  { key: "runs", label: "运行记录" },
];

export default function DeveloperConsole() {
  const { tab: tabParam } = useParams();
  const navigate = useNavigate();
  const { search } = useLocation();
  const [user, setUser] = useState(() => loadUser());
  /** 评测集 / 运行记录跟着「评测体系」权限走；没权限的人看不到，也不因为他手改 URL 就进去 */
  const canEval = user?.role === "developer" || levelOf(user, "evaluation") !== null;
  const canRelease = user?.role === "developer" || levelOf(user, "release") !== null;
  /** 老地址 /admin/developer?tab=xxx 仍然认，落地后立刻换成新路径 */
  const legacyTab = new URLSearchParams(search).get("tab");
  const wanted = (tabParam ?? legacyTab ?? "skills") as TabKey;
  const tab: TabKey = !TAB_META.some((item) => item.key === wanted)
    ? "skills"
    : wanted === "release" && !canRelease
      ? "retrieval"
      : (wanted === "evalset" || wanted === "runs") && !canEval
        ? "retrieval"
        : wanted;
  const tabLabel = TAB_META.find((item) => item.key === tab)?.label ?? "开发者后台";
  /** 提示词配置和模型配置共用同一把写权限；没有就只在标题旁挂「只读」，不再铺一条横幅。 */
  const promptReadOnly =
    (tab === "prompts" || tab === "model") && !canEditPath(user, "/admin/config/llm");
  const [overview, setOverview] = useState<RagOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [promptVersions, setPromptVersions] = useState<PromptVersionMap | null>(null);
  const [promptNote, setPromptNote] = useState("");
  const [exampleStats, setExampleStats] = useState<{
    standard: number;
    regression: number;
    adversarial: number;
  } | null>(null);
  const [retrievalOnlineId, setRetrievalOnlineId] = useState<number | null>(null);

  /** 地址与页签对齐：/admin/developer 补成 /admin/developer/skills，越权的页签退回检索策略 */
  useEffect(() => {
    if (tabParam === tab) return;
    navigate(`/admin/developer/${tab}`, { replace: true });
  }, [navigate, tab, tabParam]);

  /** 权限键会随版本增加；登录时缓存的老 user 可能没有 release，进页面先跟后端对齐一次。 */
  useEffect(() => {
    let alive = true;
    api
      .me()
      .then((me) => {
        if (!alive) return;
        setUser(me);
        const token = getToken();
        if (token) saveAuth(token, me);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const loadRetrievalOnline = useCallback(async () => {
    try {
      const data = await api.getRetrievalVersions();
      setRetrievalOnlineId(data.online_id);
    } catch {
      setRetrievalOnlineId(null);
    }
  }, []);

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.getRagOverview();
      setOverview(data);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取检索配置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  /** 提示词版本只有主管读得到；没权限就在面板里说明，不弹错误 */
  const loadPromptVersions = useCallback(async () => {
    try {
      const entries = await Promise.all(
        LLM_NODES.map(async (node) => {
          const data = await api.getLlmNodePrompts(node.key);
          const current = data.prompts.find((item) => item.is_current) ?? null;
          return [
            node.key,
            {
              version: data.online?.version || data.current_version || "",
              at: current?.created_at ?? null,
              code: data.online?.source === "code",
            },
          ] as const;
        }),
      );
      setPromptVersions(Object.fromEntries(entries));
      setPromptNote("");
    } catch {
      setPromptVersions(null);
      setPromptNote("读不到当前版本：提示词版本只对主管开放。");
    }
  }, []);

  /** 黄金/回归道数：只有能看评测集的人才拉得到，失败就空着 */
  const loadExampleStats = useCallback(async () => {
    if (!canEval) return;
    try {
      const data = await api.getEvalExampleStats();
      setExampleStats({
        standard: data.standard,
        regression: data.regression,
        adversarial: data.adversarial,
      });
    } catch {
      setExampleStats(null);
    }
  }, [canEval]);

  const load = useCallback(async () => {
    await Promise.all([
      loadOverview(),
      loadPromptVersions(),
      loadExampleStats(),
      loadRetrievalOnline(),
    ]);
  }, [loadOverview, loadPromptVersions, loadExampleStats, loadRetrievalOnline]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="adm-page dev-console">
      <header className="adm-page-head adm-page-head--rule">
        <div className="dev-title-row">
          <h1 className="adm-page-title">{tabLabel}</h1>
          {promptReadOnly ? (
            <span className="adm-badge" title="当前账号只有查看权限">
              只读
            </span>
          ) : null}
        </div>
      </header>

      {tab !== "release" && tab !== "copilot" ? (
        <DeveloperLiveConfig
          overview={overview}
          promptVersions={promptVersions}
          promptNote={promptNote}
          exampleStats={exampleStats}
          retrievalOnlineId={retrievalOnlineId}
        />
      ) : null}

      {error &&
      tab !== "evalset" &&
      tab !== "runs" &&
      tab !== "prompts" &&
      tab !== "model" &&
      tab !== "copilot" &&
      tab !== "skills" ? (
        <div className="dev-error">{error}</div>
      ) : null}

      {tab === "skills" ? (
        <SkillManager />
      ) : tab === "release" ? (
        <ReleaseManager />
      ) : tab === "evalset" ? (
        <EvalSet embedded />
      ) : tab === "runs" ? (
        <EvalSet embedded view="runs" />
      ) : tab === "prompts" ? (
        <DeveloperPrompts
          onOpenRuns={(experimentId) => {
            if (experimentId != null) {
              try {
                localStorage.setItem("dev.runEval.openBatch", String(experimentId));
              } catch {
                /* ignore */
              }
            }
            navigate("/admin/developer/runs");
          }}
          onOpenEvalset={() => navigate("/admin/developer/evalset")}
        />
      ) : tab === "model" ? (
        <DeveloperModelConfig />
      ) : tab === "copilot" ? (
        <CopilotConfigPage />
      ) : loading && !overview ? (
        <PanelSkeleton
          preset={tab === "chunks" ? "table" : "form"}
          rows={6}
          label="正在读取检索配置"
        />
      ) : overview ? (
        tab === "retrieval" ? (
          <RetrievalDebugPanel overview={overview} onSaved={loadOverview} />
        ) : (
          <ChunkManagerPanel overview={overview} onOverviewChange={loadOverview} />
        )
      ) : null}
    </div>
  );
}
