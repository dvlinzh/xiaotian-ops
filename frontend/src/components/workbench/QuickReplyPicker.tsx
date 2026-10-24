import { useState } from "react";

import { QUICK_REPLY_GROUPS, QUICK_REPLY_TOP } from "../../quickReplies";

export default function QuickReplyPicker({ onPick }: { onPick: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const pick = (text: string) => {
    onPick(text);
    setOpen(false);
  };
  return (
    <div className="wb-quick-wrap">
      <div className="wb-quick">
        <span className="wb-quick-label">常用回复</span>
        {QUICK_REPLY_TOP.map((reply) => (
          <button
            key={reply.id}
            type="button"
            className="wb-quick-btn"
            onClick={() => pick(reply.text)}
          >
            {reply.label}
          </button>
        ))}
        <button type="button" className="wb-quick-more" onClick={() => setOpen((value) => !value)}>
          {open ? "收起" : "全部"}
        </button>
      </div>
      {open ? (
        <div className="wb-quick-pop">
          {QUICK_REPLY_GROUPS.map((group) => (
            <div className="wb-quick-group" key={group.key}>
              <h4>{group.label}</h4>
              {group.items.map((reply) => (
                <button
                  key={reply.id}
                  type="button"
                  className="wb-quick-item"
                  onClick={() => pick(reply.text)}
                >
                  <b>{reply.label}</b>
                  {reply.text}
                </button>
              ))}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
