// 运营中心 · 配置 · 资源与工具：Tools / Skills / 知识库 / 连接器合并一页，页内切换。
import { useParams } from "react-router-dom";

import { AdminSubtabs } from "../AdminSubnav";
import { CONFIG_CONNECTORS } from "../data/configmodel";
import ResourceManager, { buildKb, buildSkills, buildTools } from "../components/ResourceManager";
import "./config.css";

type ResTab = "tools" | "skills" | "kb" | "connectors";

const TABS: { key: ResTab; label: string; title: string; note: string }[] = [
  {
    key: "tools",
    label: "Tools 工具",
    title: "Tools",
    note: "金额与日期以工具返回值为准；bot 不执行资金操作，退款由客服手动确认。",
  },
  {
    key: "skills",
    label: "Skills 技能",
    title: "Skills",
    note: "技能只决定处理方式；金额、日期与政策以工具返回为准，不承诺结果。",
  },
  {
    key: "kb",
    label: "知识库",
    title: "知识库",
    note: "v1 不接向量检索：知识文件只用于人工查阅，规则以「查规则」工具返回为准。",
  },
  {
    key: "connectors",
    label: "连接器",
    title: "连接器",
    note: "接入后顾客消息才会真正进入客服助手。",
  },
];

export default function ConfigResources() {
  const { tab: tabKey } = useParams();
  const tab = TABS.find((item) => item.key === tabKey) ?? TABS[0];

  return (
    <div className="adm-page cfg-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">资源与工具</h1>
      </div>
      <AdminSubtabs />

      {tab.key === "connectors" ? (
        <section className="cfg-panel" aria-label="连接器清单">
          <div className="adm-table-wrap">
            <table className="adm-table cfg-table" aria-label="连接器清单">
              <thead>
                <tr>
                  <th scope="col">连接器</th>
                  <th scope="col">用途</th>
                  <th scope="col">状态</th>
                </tr>
              </thead>
              <tbody>
                {CONFIG_CONNECTORS.map((connector) => (
                  <tr key={connector.name}>
                    <td>
                      <b>{connector.name}</b>
                    </td>
                    <td className="cfg-table__desc">{connector.desc}</td>
                    <td>
                      <span className="adm-state adm-state--muted">
                        <i className="adm-state__dot" />
                        {connector.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="cfg-panel__note">{tab.note}</p>
        </section>
      ) : (
        <>
          <ResourceManager
            key={tab.key}
            kinds={[tab.key as "tools" | "skills" | "kb"]}
            initial={{
              tools: buildTools(),
              skills: buildSkills(),
              kb: buildKb(),
            }}
          />
          <p className="cfg-page-note">{tab.note}</p>
        </>
      )}
    </div>
  );
}
