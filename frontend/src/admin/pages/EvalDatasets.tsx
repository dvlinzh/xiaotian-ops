// 评测体系 · 评测集页（一级）：评测集文件夹平铺，点卡片从右侧滑出详情抽屉（不跳页、不往下撑）。
// 第一张空心「＋」卡 = 新建评测集，点开就地出草稿表单，保存才落库。
import { useState } from "react";
import { api } from "../../api";
import { SkeletonCards } from "../../components/ui/Skeleton";
import { setEvalDrag } from "../eval-dnd";
import type { EvalDataset } from "../../types";
import EvalFolderCard from "./EvalFolderCard";

type Props = {
  datasets: EvalDataset[];
  /** 抽屉里正打开的评测集：卡片留一个选中态 */
  activeId?: string;
  /** 抽屉里正打开的是跨场景标记集 */
  activeFlag?: "" | "standard" | "regression" | "adversarial";
  /** 标准集 / 回归集 / 对抗集各多少条 */
  flagCounts: { standard: number; regression: number; adversarial: number };
  /** 点卡片：打开右侧详情抽屉 */
  onOpen: (dataset: EvalDataset) => void;
  /** 点标准集 / 回归集 / 对抗集：打开跨场景聚合 */
  onOpenFlag: (flag: "standard" | "regression" | "adversarial") => void;
  onChanged: () => void;
  /** 首次读取评测集：只铺骨架，不先显示「还没有评测集」 */
  loading?: boolean;
};

export default function EvalDatasets({
  datasets,
  activeId = "",
  activeFlag = "",
  flagCounts,
  onOpen,
  onOpenFlag,
  onChanged,
  loading = false,
}: Props) {
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const openCreate = () => {
    setCreating(true);
    setName("");
    setDescription("");
    setError("");
  };

  const close = () => {
    setCreating(false);
    setError("");
  };

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.createEvalDataset({ name: trimmed, description: description.trim() });
      close();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="evs-folders">
      {error ? <p className="evc-error">{error}</p> : null}
      {loading ? (
        <SkeletonCards count={6} label="正在读取评测集" />
      ) : (
      <div className="evs-folder-grid">
        {creating ? (
          <div className="evs-folder evs-folder--form">
            <input
              className="adm-input"
              value={name}
              placeholder="评测集名称，如「退款」"
              onChange={(event) => setName(event.target.value)}
            />
            <input
              className="adm-input"
              value={description}
              placeholder="说明（可留空）"
              onChange={(event) => setDescription(event.target.value)}
            />
            <div className="evs-dsedit__ops">
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--primary"
                onClick={() => void save()}
                disabled={busy || !name.trim()}
              >
                {busy ? "保存中…" : "保存"}
              </button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={close}>
                取消
              </button>
            </div>
          </div>
        ) : (
          <button type="button" className="evs-folder evs-folder--new" onClick={openCreate}>
            <span className="evs-folder__plus" aria-hidden="true">
              ＋
            </span>
            <span className="evs-folder__name">新建评测集</span>
          </button>
        )}
        <EvalFolderCard
          title="标准集"
          description="各场景里标了标准用例的题"
          meta={`${flagCounts.standard} 条用例`}
          tone="standard"
          icon={false}
          active={activeFlag === "standard"}
          ariaCurrent={activeFlag === "standard"}
          draggable
          onDragStart={(event) =>
            setEvalDrag(event, { kind: "flag", flag: "standard", name: "标准集" })
          }
          onClick={() => onOpenFlag("standard")}
        />
        <EvalFolderCard
          title="回归集"
          description="各场景里标了回归用例的题"
          meta={`${flagCounts.regression} 条用例`}
          tone="regression"
          icon={false}
          active={activeFlag === "regression"}
          ariaCurrent={activeFlag === "regression"}
          draggable
          onDragStart={(event) =>
            setEvalDrag(event, { kind: "flag", flag: "regression", name: "回归集" })
          }
          onClick={() => onOpenFlag("regression")}
        />
        <EvalFolderCard
          title="对抗集"
          description="注入、越权、编造政策等红线题"
          meta={`${flagCounts.adversarial} 条用例`}
          tone="adversarial"
          icon={false}
          active={activeFlag === "adversarial"}
          ariaCurrent={activeFlag === "adversarial"}
          draggable
          onDragStart={(event) =>
            setEvalDrag(event, { kind: "flag", flag: "adversarial", name: "对抗集" })
          }
          onClick={() => onOpenFlag("adversarial")}
        />
        {datasets.map((item) => (
          <EvalFolderCard
            key={item.id}
            title={item.name}
            description={item.description || undefined}
            meta={`${item.example_count} 条用例`}
            active={item.id === activeId}
            ariaCurrent={item.id === activeId}
            draggable
            onDragStart={(event) =>
              setEvalDrag(event, { kind: "dataset", datasetId: item.id, name: item.name })
            }
            onClick={() => onOpen(item)}
          />
        ))}
      </div>
      )}
      {!creating && !loading && datasets.length === 0 ? (
        <p className="evc-muted">还没有评测集，点「＋」建第一个。</p>
      ) : null}
    </section>
  );
}
