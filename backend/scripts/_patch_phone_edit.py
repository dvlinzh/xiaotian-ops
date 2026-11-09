"""一次性补丁：把输入区改成手机预览里逐轮点开编辑，并把输入排到第一位。

用法：python scripts/_patch_phone_edit.py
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

OLD_TYPES = '''/** 可编辑的区块：元信息 / 输入 / 风险处理 / 参考答案 */
type SectionKey = "meta" | "input" | "risk" | "reference";

type SectionDraft = {
  goal: string;
  tags: string;
  source: string;
  splitIds: string[];
  history: string;
  message: string;
  risk: string;
  reference: string;
};
'''

NEW_TYPES = '''/** 可编辑的区块：元信息 / 风险处理 / 参考答案（输入区在手机预览里逐轮点开改） */
type SectionKey = "meta" | "risk" | "reference";

type SectionDraft = {
  goal: string;
  tags: string;
  source: string;
  splitIds: string[];
  risk: string;
  reference: string;
};
'''

OLD_OPEN = '''  const openSection = (key: SectionKey) => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
    setSection(key);    setSecDraft({
      goal: example.goal,
      tags: example.tags.join("、"),
      source: example.source,
      splitIds: [...example.split_ids],
      history: toHistoryText(example.input.history),
      message: example.input.message,
      risk: example.expected_output.risk_expect,
      reference: example.expected_output.reference,
    });
  };
'''

NEW_OPEN = '''  const openSection = (key: SectionKey) => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setEditingTurn(null);
    setError("");
    setSection(key);
    setSecDraft({
      goal: example.goal,
      tags: example.tags.join("、"),
      source: example.source,
      splitIds: [...example.split_ids],
      risk: example.expected_output.risk_expect,
      reference: example.expected_output.reference,
    });
  };
'''

OLD_SAVE = '''  /** 保存区块：按区块类型只提交对应字段。 */
  const saveSection = async () => {
    if (!section || !secDraft) return;
    if ((section === "input" && !secDraft.message.trim()) || (section === "meta" && !secDraft.goal.trim())) {
      setError(section === "input" ? "本轮输入不能为空" : "目标不能为空");
      return;
    }
    if (section === "meta" && secDraft.splitIds.length === 0) {
      setError("至少归属一个 Split");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const patch =
        section === "meta"
          ? {
              goal: secDraft.goal.trim(),
              tags: secDraft.tags
                .split(/[、,，]/)
                .map((tag) => tag.trim())
                .filter(Boolean),
              source: secDraft.source.trim(),
              split_ids: secDraft.splitIds,
            }
          : section === "input"
            ? {
                input: {
                  history: parseHistoryText(secDraft.history),
                  message: secDraft.message.trim(),
                },
              }
            : section === "risk"
              ? {
                  expected_output: {
                    ...example.expected_output,
                    risk_expect: secDraft.risk.trim(),
                  },
                }
              : {
                  expected_output: {
                    ...example.expected_output,
                    reference: secDraft.reference.trim(),
                  },
                };
      const resp = await api.updateEvalExample(example.id, patch);
      onChanged(resp.example);
      closeSection();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };
'''

NEW_SAVE = '''  /** 保存区块：按区块类型只提交对应字段。 */
  const saveSection = async () => {
    if (!section || !secDraft) return;
    if (section === "meta" && !secDraft.goal.trim()) {
      setError("目标不能为空");
      return;
    }
    if (section === "meta" && secDraft.splitIds.length === 0) {
      setError("至少归属一个 Split");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const patch =
        section === "meta"
          ? {
              goal: secDraft.goal.trim(),
              tags: secDraft.tags
                .split(/[、,，]/)
                .map((tag) => tag.trim())
                .filter(Boolean),
              source: secDraft.source.trim(),
              split_ids: secDraft.splitIds,
            }
          : section === "risk"
            ? {
                expected_output: {
                  ...example.expected_output,
                  risk_expect: secDraft.risk.trim(),
                },
              }
            : {
                expected_output: {
                  ...example.expected_output,
                  reference: secDraft.reference.trim(),
                },
              };
      const resp = await api.updateEvalExample(example.id, patch);
      onChanged(resp.example);
      closeSection();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 打开某一轮对话的编辑：历史轮次用下标，"current" 是本轮输入。 */
  const openTurn = (index: number | "current") => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setError("");
    setEditingTurn(index);
    if (index === "current") {
      setTurnDraft({ role: "customer", text: example.input.message });
    } else {
      const turn = example.input.history[index];
      setTurnDraft({ role: turn?.role ?? "customer", text: turn?.text ?? "" });
    }
  };

  const closeTurn = () => {
    setEditingTurn(null);
    setError("");
  };

  /** 保存某一轮对话：改历史里的那一轮，或改本轮输入。 */
  const saveTurn = async () => {
    if (editingTurn === null) return;
    const text = turnDraft.text.trim();
    if (!text) {
      setError("这句话不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      let input: { history: { role: string; text: string }[]; message: string };
      if (editingTurn === "current") {
        input = { history: example.input.history, message: text };
      } else {
        const history = example.input.history.map((turn, index) =>
          index === editingTurn ? { role: turnDraft.role, text } : turn,
        );
        input = { history, message: example.input.message };
      }
      const resp = await api.updateEvalExample(example.id, { input });
      onChanged(resp.example);
      closeTurn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 删掉一轮历史对话。 */
  const removeTurn = async (index: number) => {
    const history = example.input.history.filter((_, i) => i !== index);
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: example.input.message },
      });
      onChanged(resp.example);
      closeTurn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };
'''

OLD_STATE = '''  /** 正在编辑的对话轮次：数字是历史轮次下标，"current" 是本轮输入 */
'''

OLD_INPUT_SECTION = '''          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">输入</span>
              <span className="evc-sec__hint">上下文历史与本轮输入</span>
            </header>
            {section === "input" && secDraft ? (
              <div className="evc-form">
                <label className="evc-pick">
                  <span>上下文历史（每行一轮，「顾客：」「客服：」开头，可留空）</span>
                  <textarea
                    className="adm-input"
                    rows={4}
                    value={secDraft.history}
                    placeholder={"顾客：我上周买的温泉票，孩子发烧去不了，能退吗？\\n客服：可以走退款申请，需要就诊记录和就医付款凭证。"}
                    onChange={(event) => setSecDraft({ ...secDraft, history: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>本轮输入（顾客这一轮说的话）</span>
                  <textarea
                    className="adm-input"
                    rows={3}
                    value={secDraft.message}
                    onChange={(event) => setSecDraft({ ...secDraft, message: event.target.value })}
                  />
                </label>
              </div>
            ) : (
              <div className="evc-phone">
                <div className="evc-phone__bar">
                  <span className="evc-phone__dot" />
                  顾客端
                  <span className="evc-phone__hint">{example.input.history.length} 轮上下文</span>
                </div>
                <div className="evc-phone__screen">
                  {example.input.history.length > 0 ? (
                    example.input.history.map((turn, index) => (
                      <div
                        key={`${turn.role}-${index}`}
                        className={`evc-msg evc-msg--${turn.role === "customer" ? "customer" : "agent"}`}
                      >
                        <span className="evc-msg__text">{turn.text}</span>
                      </div>
                    ))
                  ) : (
                    <p className="evc-phone__empty">没有上下文，从这一轮开始</p>
                  )}
                  <div className="evc-msg evc-msg--customer evc-msg--current">
                    <span className="evc-msg__tag">本轮输入</span>
                    <span className="evc-msg__text">{example.input.message}</span>
                  </div>
                </div>
              </div>
            )}
            {sectionFooter("input")}
          </section>

'''

NEW_INPUT_SECTION = '''          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">输入</span>
              <span className="evc-sec__hint">点任意一句话就能改</span>
            </header>
            <div className="evc-phone">
              <div className="evc-phone__bar">
                <span className="evc-phone__dot" />
                顾客端
                <span className="evc-phone__hint">{example.input.history.length} 轮上下文</span>
              </div>
              <div className="evc-phone__screen">
                {example.input.history.length > 0 ? (
                  example.input.history.map((turn, index) => (
                    <div
                      key={`${turn.role}-${index}`}
                      className={`evc-msg evc-msg--${turn.role === "customer" ? "customer" : "agent"}`}
                    >
                      {editingTurn === index ? (
                        <div className="evc-msg__edit">
                          <select
                            className="adm-input"
                            value={turnDraft.role}
                            onChange={(event) => setTurnDraft({ ...turnDraft, role: event.target.value })}
                            aria-label="这一轮是谁说的"
                          >
                            <option value="customer">顾客</option>
                            <option value="agent">客服</option>
                          </select>
                          <textarea
                            className="adm-input"
                            rows={2}
                            value={turnDraft.text}
                            onChange={(event) => setTurnDraft({ ...turnDraft, text: event.target.value })}
                          />
                          <div className="evc-msg__actions">
                            <button
                              type="button"
                              className="adm-btn adm-btn--sm adm-btn--primary"
                              onClick={() => void saveTurn()}
                              disabled={saving}
                            >
                              {saving ? "保存中…" : "保存"}
                            </button>
                            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeTurn}>
                              取消
                            </button>
                            <button
                              type="button"
                              className="adm-btn adm-btn--sm adm-btn--danger"
                              onClick={() => void removeTurn(index)}
                              disabled={saving}
                            >
                              删除
                            </button>
                          </div>
                        </div>
                      ) : (
                        <button
                          type="button"
                          className="evc-msg__btn"
                          onClick={() => openTurn(index)}
                          title="点这一句可以改"
                        >
                          <span className="evc-msg__text">{turn.text}</span>
                        </button>
                      )}
                    </div>
                  ))
                ) : (
                  <p className="evc-phone__empty">没有上下文，从这一轮开始</p>
                )}
                <div className="evc-msg evc-msg--customer evc-msg--current">
                  {editingTurn === "current" ? (
                    <div className="evc-msg__edit">
                      <textarea
                        className="adm-input"
                        rows={2}
                        value={turnDraft.text}
                        placeholder="顾客这一轮说的话"
                        onChange={(event) => setTurnDraft({ ...turnDraft, text: event.target.value })}
                      />
                      <div className="evc-msg__actions">
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--primary"
                          onClick={() => void saveTurn()}
                          disabled={saving}
                        >
                          {saving ? "保存中…" : "保存"}
                        </button>
                        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeTurn}>
                          取消
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="evc-msg__btn"
                      onClick={() => openTurn("current")}
                      title="点这句话可以改"
                    >
                      <span className="evc-msg__tag">本轮输入</span>
                      <span className="evc-msg__text">{example.input.message}</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </section>

'''


def main() -> None:
    text = TARGET.read_bytes().decode("utf-8").replace("\r\n", "\n")
    pairs = [
        (OLD_TYPES, NEW_TYPES),
        (OLD_OPEN, NEW_OPEN),
        (OLD_SAVE, NEW_SAVE),
        (OLD_INPUT_SECTION, NEW_INPUT_SECTION),
    ]
    for old, new in pairs:
        if old not in text:
            raise SystemExit(f"未找到：{old[:60]}")
        text = text.replace(old, new, 1)
    TARGET.write_bytes(text.encode("utf-8"))
    print("patched", TARGET)


if __name__ == "__main__":
    main()
