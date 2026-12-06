// 评测集 → 运行评测横条 的拖拽载荷。两边共用，避免字符串对不上。
import type { DragEvent } from "react";

export type EvalDragPayload =
  | { kind: "dataset"; datasetId: string; name: string }
  | { kind: "flag"; flag: "standard" | "regression" | "adversarial"; name: string };

export const EVAL_DND_TYPE = "application/x-eval-pick";

export function setEvalDrag(event: DragEvent, payload: EvalDragPayload) {
  const raw = JSON.stringify(payload);
  event.dataTransfer.setData(EVAL_DND_TYPE, raw);
  event.dataTransfer.setData("text/plain", raw);
  event.dataTransfer.effectAllowed = "copy";
}

export function readEvalDrag(event: DragEvent): EvalDragPayload | null {
  const raw =
    event.dataTransfer.getData(EVAL_DND_TYPE) || event.dataTransfer.getData("text/plain");
  if (!raw) return null;
  try {
    const data = JSON.parse(raw) as EvalDragPayload;
    if (
      data.kind === "flag" &&
      (data.flag === "standard" || data.flag === "regression" || data.flag === "adversarial")
    ) {
      return data;
    }
    if (data.kind === "dataset" && data.datasetId) return data;
    return null;
  } catch {
    return null;
  }
}
