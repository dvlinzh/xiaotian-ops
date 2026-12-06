import type { Agent, ConversationListItem, ConversationSummary } from "../../types";

interface Props {
  supervisor: boolean;
  items: ConversationListItem[];
  agents: Agent[];
  summary: ConversationSummary | null;
}

/** 工作台页头：只留标题。计数在页签和队列里都有，页头不再重复一遍。 */
export default function SharedHeader(_props: Props) {
  return (
    <header className="wb-head">
      <div className="wb-head-main">
        <h1>工作台</h1>
      </div>
    </header>
  );
}
