// 历史会话 → 用例：左边原文，右边表单，末条顾客发言是本轮输入。
// 用例表单与诊断页共用 ExampleForm，两个入口写出来的题必须长得一样。
import { useEffect, useState } from "react";

import { api } from "../../api";
import type { EvalDataset, ObserveSessionDetail } from "../../types";
import ExampleForm, {
  emptyExampleForm,
  toExamplePayload,
  type ExampleFormInvalid,
  type ExampleFormValue,
} from "../pages/ExampleForm";
import FieldTip from "./FieldTip";
import { channelLabel } from "./SessionSource";
import "./session-eval.css";

const flatText = (text: string) => (text ?? "").replace(/\s+/g, " ").trim();
const clip = (text: string, max: number) => {
  const flat = flatText(text);
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
};

const sessionText = (detail: ObserveSessionDetail) =>
  detail.messages
    .filter((message) => message.role !== "tool")
    .map((message) => `${message.role === "user" ? "顾客" : "客服"}：${flatText(message.content)}`)
    .join("\n");

/** 最后一条顾客发言当本轮输入，前面的当上下文。 */
const splitContext = (text: string) => {
  const lines = text.split("\n").map((line) => line.trim()).filter(Boolean);
  let cut = -1;
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    if (lines[index].startsWith("顾客")) {
      cut = index;
      break;
    }
  }
  if (cut < 0) return { message: "", historyText: lines.join("\n") };
  const match = lines[cut].match(/^顾客\s*[：:]\s*(.*)$/);
  return {
    message: match ? match[1].trim() : lines[cut],
    historyText: lines.slice(0, cut).join("\n"),
  };
};

const autoName = (detail: ObserveSessionDetail) => {
  const first = detail.messages.find((message) => message.role === "user");
  return clip(first?.content || detail.session.request_summary || "", 24);
};

/** 拆成说话人 + 内容，左侧按对话顺序展示，不直接摊一整块文本。 */
const transcriptLines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
      return {
        role: match?.[1] === "客服" ? "agent" : "customer",
        text: match ? match[2].trim() : line,
      };
    });

export default function SessionEvalDialog({
  detail,
  onClose,
  onSaved,
}: {
  detail: ObserveSessionDetail;
  onClose: () => void;
  onSaved: (example: { id: string; dataset_name: string }) => void;
}) {
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [draft, setDraft] = useState<ExampleFormValue>(() => ({
    ...emptyExampleForm(),
    name: autoName(detail),
    source: "线上会话",
    message: splitContext(sessionText(detail)).message,
    historyText: splitContext(sessionText(detail)).historyText,
  }));
  const [context, setContext] = useState(() => sessionText(detail));
  const [editing, setEditing] = useState(false);
  const [invalid, setInvalid] = useState<ExampleFormInvalid | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .getEvalDatasets()
      .then((res) => {
        if (alive) setDatasets(res.datasets ?? []);
      })
      .catch((err: unknown) => {
        if (alive) setError(err instanceof Error ? err.message : "读取评测集失败");
      });
    return () => {
      alive = false;
    };
  }, []);

  const changeContext = (text: string) => {
    setContext(text);
    setInvalid(null);
    const { message, historyText } = splitContext(text);
    setDraft((prev) => ({ ...prev, message, historyText }));
  };

  const save = async () => {
    if (!draft.name.trim()) {
      setInvalid({ field: "name", text: "请填写用例名称" });
      return;
    }
    if (!draft.message.trim()) {
      setInvalid({ field: "message", text: "请补一句顾客发言" });
      return;
    }
    if (!draft.datasetId) {
      setInvalid({
        field: "datasetId",
        text: datasets.length > 0 ? "请选择评测集" : "还没有评测集，请先创建",
      });
      return;
    }
    if (!draft.goal.trim()) {
      setInvalid({ field: "goal", text: "请填写正确做法" });
      return;
    }
    setInvalid(null);
    setSaving(true);
    setError("");
    try {
      const res = await api.addObserveEvalExample(
        detail.session.session_id,
        toExamplePayload(draft, {
          source: "历史会话",
          source_session_id: detail.session.session_id,
        }),
      );
      onSaved(res.example);
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建用例失败");
    } finally {
      setSaving(false);
    }
  };

  const lines = transcriptLines(context);
  const currentIndex = lines.reduce(
    (last, line, index) => (line.role === "customer" ? index : last),
    -1,
  );

  return (
    <div className="sed" role="dialog" aria-modal="true" aria-labelledby="sed-title">
      <button type="button" className="sed__mask" aria-label="关闭" onClick={onClose} />
      <section className="sed__card">
        <header className="sed__head">
          <div className="sed__heading">
            <span className="sed__eyebrow">评测用例</span>
            <h2 id="sed-title">新建用例</h2>
            <p className="sed__sub">
              会话 {detail.session.conversation_no || "历史会话"} · 把这次对话整理成可复跑的评测题
            </p>
          </div>
          <button type="button" className="sed__close" aria-label="关闭" onClick={onClose}>
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            >
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        </header>

        <div className="sed__body">
          <section className="sed__source" aria-label="会话原文">
            <header className="sed__source-head">
              <div>
                <h3>会话原文</h3>
                <p>最后一轮顾客发言作为本轮输入</p>
              </div>
              <div className="sed__source-tools">
                <span className="adm-badge">{channelLabel(detail.session.channel)}</span>
                <button
                  type="button"
                  className="sed__textbtn"
                  onClick={() => setEditing((open) => !open)}
                >
                  {editing ? "完成" : "编辑"}
                </button>
              </div>
            </header>

            <FieldTip
              open={invalid?.field === "message"}
              text={invalid?.field === "message" ? invalid.text : ""}
            >
              {editing ? (
                <textarea
                  className="sed__editor"
                  value={context}
                  aria-label="编辑会话原文"
                  onChange={(event) => changeContext(event.target.value)}
                />
              ) : (
                <div className="sed__transcript" role="group" aria-label="会话对话">
                  {lines.map((line, index) => (
                    <div
                      key={`${index}-${line.text.slice(0, 8)}`}
                      className={`sed__line is-${line.role}${
                        index === currentIndex ? " is-current" : ""
                      }`}
                    >
                      <span className="sed__speaker">
                        {line.role === "agent" ? "客服" : "顾客"}
                      </span>
                      <p>{line.text}</p>
                      {index === currentIndex ? <span className="sed__current">本轮输入</span> : null}
                    </div>
                  ))}
                </div>
              )}
            </FieldTip>

            <footer className="sed__source-foot">
              <span>{detail.session.conversation_no || "历史会话"}</span>
              <span>{detail.session.turn_count || lines.length} 轮对话</span>
            </footer>
          </section>

          <section className="sed__form" aria-label="用例内容">
            <header className="sed__form-head">
              <div>
                <h3>用例内容</h3>
                <p>名称、正确做法和评测集为必填，创建后直接进入所选评测集。</p>
              </div>
            </header>
            <ExampleForm
              value={draft}
              onChange={(next) => {
                setDraft(next);
                setInvalid(null);
              }}
              datasets={datasets}
              omit={["message", "historyText", "source"]}
              invalid={invalid}
            />
          </section>
        </div>

        <footer className="sed__foot">
          <p className={`sed__foot-note${error ? " is-error" : ""}`}>
            {error || "创建后会立即加入所选评测集。"}
          </p>
          <div className="sed__actions">
            <button type="button" className="adm-btn" onClick={onClose}>
              取消
            </button>
            <button
              type="button"
              className="adm-btn adm-btn--primary"
              disabled={saving}
              onClick={() => void save()}
            >
              {saving ? "创建中…" : "创建用例"}
            </button>
          </div>
        </footer>
      </section>
    </div>
  );
}
