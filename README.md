# 小天客服 Ops

面向本地生活客服场景的全栈智能体工作台。Electron 负责桌面外壳与窗口生命周期，React 负责界面，FastAPI + LangGraph 负责对话、订单、退款、知识库与评测。项目简称「小天客服 Ops」，桌面产品名仍是「本地宝小天客服 Ops」，默认租户是「天天周末」。

代码仓库：<https://github.com/dvlinzh/xiaotian-ops>（私有，由原 `ttzmchatbot` 仓库改名）。项目复盘见 [`docs/项目复盘-2026-12.md`](docs/项目复盘-2026-12.md)。

> 当前库内是演示数据，页面上已有「演示数据」标识；没有额外增加新的示例数据，也没有把演示数据包装成真实经营数据。

## 一眼看项目

![工作台](docs/screenshots/03-workbench.png)

工作台把会话队列、顾客聊天、订单侧栏和 AI 执行轨迹放在同一屏，客服可以直接接管、回复和交还。

| 看板 | 订单 |
| --- | --- |
| ![看板](docs/screenshots/02-dashboard.png) | ![订单](docs/screenshots/05-orders.png) |

| 评测集 | 知识库管理 |
| --- | --- |
| ![评测集](docs/screenshots/07-evalset.png) | ![知识库](docs/screenshots/09-knowledge.png) |

| 排班管理 | 模型配置 |
| --- | --- |
| ![排班](docs/screenshots/11-shift.png) | ![模型](docs/screenshots/10-model.png) |

顾客会话端与问题诊断：

| 顾客端 | 会话诊断 |
| --- | --- |
| ![顾客端](docs/screenshots/04-customer.png) | ![诊断](docs/screenshots/08-diagnosis.png) |

权限管理：

![权限管理](docs/screenshots/12-permissions.png)

登录页与历史会话：

![登录](docs/screenshots/01-login.png)

![历史会话](docs/screenshots/06-sessions.png)

## Copilot（接管建议）

Copilot 不是第二套 Agent，而是挂在现有 Agent 主链上的交付模式：建议回复由 `think / respond` 产出，外层 `package` 只做代码组装，不新增 `suggest` 大模型节点。

- **没有自己的提示词和版本**：始终跟随线上 `think / respond`，不锁版本、不分叉。
- **只填入输入框，不自动发送**：客服确认后再发，避免越权。
- **只展示建议回复**：工作台不再展示「建议动作」，把注意力留给可直接采用的回复。
- **依据放在右栏**：不塞进建议卡片；在「会话摘要 → 关联订单」下面单列「制度依据」，优先取产品规则，再检索知识库制度片段。
- **重点句黄标**：制度原文里的退款时限、手续费、到账时间等关键句用黄色荧光标出。
- **退款后快捷回复**：人工执行退款后，卡片自动从「退款前确认」切换为「退款后快捷回复」。
- **全局与个人双开关**：全局默认开启，只有开发者能关；个人默认开启；全局关闭不影响 Agent 正常客服回复。
- **交付条数**：默认 2 条建议回复，最多 3 条。


开发者可以在 `/admin/developer/copilot` 维护交付参数、查看组合预览和进入评测：

![Copilot 配置](docs/screenshots/13-copilot-config.png)

生成中不假装流式，文字行用骨架屏闪烁，完成后整块出现：

![Copilot 生成中](docs/screenshots/14-copilot-generating.png)

依据抽屉只放命中的原文和出处，关键句用黄色标出：

![Copilot 依据原文](docs/screenshots/15-copilot-evidence.png)

接管后的接待会话里，建议条只保留可采用的回复，出现在输入框上方；诉求改写和制度依据在右栏：

![工作台 Copilot 建议](docs/screenshots/16-copilot-workbench.png)

人工执行退款后，卡片切换为「退款后快捷回复」，直接点「采用回复」即可：

![工作台 Copilot 退款后快捷回复](docs/screenshots/17-copilot-post-refund.png)

## 这个项目解决什么

客服场景不是「会聊天」就够了，真正的工作流要同时处理：

- **售前**：按城市、人数、日期、预算和偏好给出候选与理由。
- **查单与退款**：核对订单、出行时间、退款规则和可退金额，生成申请工单；资金动作仍由人工确认。
- **改期**：按「退旧买新」说明风险与入口，不替顾客做资金操作。
- **投诉与转人工**：整理上下文、生成交接摘要，交给人工继续。
- **运营与质检**：历史会话、问题诊断、评测集、评估器、模型配置、知识库、排班和权限。
- **过程可解释**：每轮显示节点时间线、工具调用、事实本、任务本和校验结果，方便排查。

## Electron 外壳

项目没有套 Electron 默认骨架：

- `electron/main.cjs` 使用无边框窗口，React 里的 `.adp-titlebar` 就是拖拽区。
- 右侧最小化 / 最大化 / 关闭按钮通过 `preload.cjs` 暴露的 `window.desktop` 调用主进程，不在页面里直接碰 Node。
- 生产构建通过自定义 `app://` 协议加载 `frontend/dist`，并把 `/api` 反向代理到本机 Python 后端；开发模式加载 Vite，继续走 Vite 代理。
- 后端由 Electron 启动和回收；生产包默认把 SQLite 放到用户数据目录，开发模式使用 `backend/data/app.db`。
- 品牌图标只作为应用启动图标（桌面 / 开始菜单 / 任务栏）使用，不进入页面布局；页面视觉仍沿用原有网页端设计。

窗口按钮只有在 Electron 环境才渲染；浏览器里打开同一套前端不会出现这组按钮。

## 快速启动

### 1. 准备 Python 后端

在项目根目录：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

### 2. 安装前端与 Electron 依赖

```powershell
npm install
```

`npm install` 会安装 Electron / electron-builder，并通过 `postinstall` 安装 `frontend` 的依赖。

### 3. 开发模式

```powershell
npm run dev
```

它会先启动 Vite（`127.0.0.1:5173`），再启动 Electron；关闭 Electron 会一起收掉 Vite。

### 4. 生产构建后启动

```powershell
npm run start
```

先构建 `frontend/dist`，再由 Electron 通过 `app://` 加载。

### 5. 打 Windows 安装包

```powershell
npm run dist
```

输出在 `release/`。安装包内的 Electron 会带前端和 `backend` 源码，但 **Python 运行时和依赖不打进安装包**；目标机器仍需可用的 Python 环境，或后续用 PyInstaller 把后端打成独立可执行文件。这是当前版本的明确边界，不把「Electron 壳」说成「完全免安装的绿色包」。

## 目录

```text
electron/
  main.cjs        # 无边框窗口、app:// 协议、后端启动/回收、窗口 IPC
  preload.cjs     # 只暴露窗口控制 API
  dev.cjs         # Vite + Electron 开发启动器
frontend/         # React + Vite + TypeScript
backend/          # FastAPI + SQLAlchemy/SQLite + LangGraph
knowledge/        # 制度与产品知识
docs/screenshots/ # 项目截图
scripts/          # 图标生成、截图、开发辅助
```

Copilot 的同步脚本：`scripts/sync_copilot.py` 把配置页、接口和接入点同步到原始开发项目；`--check` 只检查差异，不写文件。

## 主要页面

- `/login`：工号 / 手机号 / 快捷登录。
- `/admin/dashboard`：看板。
- `/admin/workbench`：客服工作台，含会话队列、聊天、订单和过程面板。
- `/admin/customer`：顾客会话端。
- `/admin/orders`：订单列表与详情。
- `/admin/observe`：历史会话。
- `/admin/diagnosis`：会话问题诊断。
- `/admin/developer/evalset`：评测集与评估器。
- `/admin/developer/copilot`：Copilot 配置（仅开发者），含交付参数、组合预览和评测入口。
- `/admin/knowledge-admin`：知识库管理。
- `/admin/shift-schedule`：排班管理。
- `/admin/developer/model`：模型配置（仅开发者）。

## 启动桌面版

双击桌面快捷方式「本地宝小天客服 Ops」，或项目根目录的 `启动小天客服.vbs`。这两个入口直接拉起 Electron，不经过 PowerShell / cmd，不会弹命令窗。

命令行调试（会保留启动日志）用 `scripts\start_electron.ps1`；`scripts\start_electron_debug.cmd` 只是调试入口，不要作为日常启动方式。

## 测试

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -m key -q
```

日常改动用 `key` 关键集；合并前再跑全量：

```powershell
..\.venv\Scripts\python.exe -m pytest -m "" -q
```

`pytest.ini` 已启用超时和并行；关键集覆盖核心对话、退款、改期、售前、订单、会话、权限和评测集接口。当前全量基线：**736 passed / 1 skipped，约 59 秒**（16 逻辑核，10 个 worker）。

## 当前边界

- 演示数据不是生产数据；真实接入需要替换账号、订单、知识库和模型 Key。
- 退款只生成申请工单，不执行资金操作。
- 安装包暂不内置 Python；跨机器分发前需要补齐运行时。
- 部分运营页面仍以本地 SQLite 为主，未接公司统一账号、工单和消息网关。
- Copilot 工作台建议条已接入「接待中」会话：只展示建议回复，制度依据放在右栏，采用只填入输入框；当前建议由本地装配层根据订单、工单状态和知识库检索生成，接入线上 `think / respond` 独立建议接口是下一步。
