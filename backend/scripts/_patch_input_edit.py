"""一次性补丁：输入区整体切成一个纯文本大框编辑。

用法：python scripts/_patch_input_edit.py
"""

from pathlib import Path

TARGET = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "admin"
    / "pages"
    / "ExampleCard.tsx"
)

# --- 状态 ---
OLD_STATE = '''  /** 正在起草的新一轮，insertAt 是插入位置（插在这一轮之前；末尾为 -1） */
  const [draftTurn, setDraftTurn] = useState<{ insertAt: number } | null>(null);'''

NEW_STATE = '''  /** 正在起草的新一轮，insertAt 是插入位置（插在这一轮之前；末尾为 -1） */
  const [draftTurn, setDraftTurn] = useState<{ insertAt: number } | null>(null);
  /** 输入区整体进入文本编辑 */
  const [inputEditing, setInputEditing] = useState(false);
  const [inputDraft, setInputDraft] = useState("");'''

# --- 工具函数 ---
OLD_HELPERS = '''const toHistoryText = (turns: { role: string; text: string }[]) =>
  turns.map((turn) => `${turn.role === "customer" ? "顾客" : "客服"}：${turn.text}`).join("\\n");
'''

NEW_HELPERS = '''/** 历史对话拍平成纯文本：每行一轮，「顾客：」「客服：」开头。 */
const toHistoryText = (turns: { role: string; text: string }[]) =>
  turns.map((turn) => `${turn.role === "customer" ? "顾客" : "客服"}：${turn.text}`).join("\\n");

/** 纯文本还原成历史对话；末行没有前缀时算本轮输入。 */
const parseHistoryText = (value: string): { role: string; text: string }[] =>
  value
    .split("\\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(顾客|客服)\\s*[：:]\\s*(.*)$/);
      if (!match) return { role: "customer", text: line };
      return {
        role: match[1] === "客服" ? "agent" : "customer",
        text: match[2].trim(),
      };
    });
'''

# --- 打开 / 保存 / 取消 ---
OLD_OPEN = '''  const openTurn = (index: number | "current") => {'''

NEW_OPEN = '''  /** 输入区进入整体文本编辑。 */
  const openInputEdit = () => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setDraftTurn(null);
    setError("");
    setInputEditing(true);
    setInputDraft(
      toHistoryText(example.input.history) +
        (example.input.history.length ? "\\n" : "") +
        `顾客：${example.input.message}`,
    );
  };

  const closeInputEdit = () => {
    setInputEditing(false);
    setInputDraft("");
    setError("");
  };

  /** 保存输入区的整体文本编辑。 */
  const saveInputEdit = async () => {
    const lines = parseHistoryText(inputDraft);
    if (lines.length === 0) {
      setError("输入不能为空");
      return;
    }
    const last = lines[lines.length - 1];
    const history = lines.slice(0, -1).map((turn) => ({
      role: turn.role,
      text: turn.text,
    }));
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: last.text },
      });
      onChanged(resp.example);
      closeInputEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const openTurn = (index: number | "current") => {'''

# --- 渲染：整块替换 ---
OLD_RENDER = '''            <ol className="evc-turns">
              {example.input.history.map((turn, index) => ('''

NEW_RENDER = '''            {inputEditing ? (
              <div className="evc-item__edit">
                <textarea
                  className="adm-input"
                  rows={10}
                  autoFocus
                  value={inputDraft}
                  placeholder={"顾客：我上周买的温泉票，孩子发烧去不了，能退吗？\\n客服：可以走退款申请，需要就诊记录和就医付款凭证。\\n顾客：就诊记录我拍给你了"}
                  onChange={(event) => setInputDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") closeInputEdit();
                    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                      void saveInputEdit();
                    }
                  }}
                />
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveInputEdit()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeInputEdit}>
                    取消
                  </button>
                </div>
              </div>
            ) : (
              <>
            <ol className="evc-turns">
              {example.input.history.map((turn, index) => ('''

OLD_RENDER_END = '''              </li>
            </ol>
          </section>'''

NEW_RENDER_END = '''              </li>
            </ol>
                <div className="evc-block__foot">
                  <button type="button" className="evc-linkbtn" onClick={openInputEdit}>
                    编辑
                  </button>
                </div>
              </>
            )}
          </section>'''


def main() -> None:
    text = TARGET.read_bytes().decode("utf-8").replace("\\r\\n", "\\n")
    for old, new in (
        (OLD_STATE, NEW_STATE),
        (OLD_HELPERS, NEW_HELPERS),
        (OLD_OPEN, NEW_OPEN),
        (OLD_RENDER, NEW_RENDER),
        (OLD_RENDER_END, NEW_RENDER_END),
    ):
        if old not in text:
            raise SystemExit(f"未找到：{old[:70]}")
        text = text.replace(old, new, 1)
    TARGET.write_bytes(text.encode("utf-8"))
    print("patched", TARGET)


if __name__ == "__main__":
    main()
