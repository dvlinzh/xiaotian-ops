import React from "react";
import ReactDOM from "react-dom/client";

import App from "./App";
// 令牌必须最先加载，后面的层只消费变量。
import "./styles/tokens.css";
import "./styles.css";
import "./admin/admin.css";
import "./admin/admin-ui.css";
import "./admin/admin-pro.css";
// 统一视觉层：必须最后加载，统一按钮 / 卡片 / 间距。
import "./styles/ui.css";
// 冷白视觉层：固定在 <html data-skin="gemini"> 下生效。
import "./styles/skin-gemini.css";
import "./styles/workbench-gemini.css";
// 冷白皮肤下的工作台平铺版
import "./styles/workbench-gemini-flat.css";
// M3 Expressive 整页骨架：叠在平铺版之上
import "./styles/workbench-gemini-m3.css";
// 滚动条：全站一套细胶囊，删掉这一行即回到浏览器默认。
// 会话工作区（订单 / 历史会话 / 诊断 / 值班）页面内部的 M3 层：删掉即回原样。
import "./styles/conversation-m3.css";
import "./styles/scrollbars.css";
// 右侧抽屉：统一从内容面内边缘伸出，四角 16、无阴影。删掉即回各页原样。
import "./styles/drawers.css";
// 异常状态：顶部通栏条 + 整块断线遮罩，同一套语汇。删掉即回旧药丸。
import "./styles/status.css";
// 白底 + 灰卡：全站唯一的一层页面配色 / 栏宽 / 卡壳登记。删掉即回「灰底白卡」。
import "./styles/white-base.css";
// 骨架屏：全站唯一实现，页面只消费 .skl-* 与版式预设。
import "./styles/skeleton.css";

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
