# Gemini / Antigravity 风格拆解与重制提示词

> 状态：提案，未定稿（2026-12-05）。
> 用途：交给 AI 编码 Agent 做视觉层重构的输入，不是第二份设计规范。
> 一旦定稿，必须并回 `DESIGN.md` v3 并删除本文件的"提示词"部分，仓库里只留一份规范。

---

## 1. 两个风格在卖什么

它们不是同一件事的两种做法，是两个相反的方向。

| 维度 | Gemini（gemini.google.com） | Antigravity（Agent Manager） |
|---|---|---|
| 用户 | 消费者 | 开发者 |
| 画布 | 冷白 `#f8fafd` | 近黑 `#131314` |
| 结构 | 单列居中，大量留白 | 三栏铺满，面板切分 |
| 边界 | 无边框，靠面色 + 微阴影分层 | 1px 细线，零阴影 |
| 圆角 | 全圆：交互元素一律 pill，卡片 16–32 | 小圆：控件 8，卡片 12 |
| 色彩 | 四色光谱渐变（蓝→紫→粉→黄） | 单一蓝 + 语义色，无渐变 |
| 字体 | 大字号标题 32–48，字重 400/500 | 11–13px，标签全大写，数字等宽 |
| 密度 | Comfortable，一屏一件事 | Compact，一屏多个任务 |
| 动效 | 渐变呼吸、240ms 缓入 | 几乎没有，只做状态切换 |
| 情绪 | 友好、乐观、"它在想" | 冷静、精密、"它在跑" |

一句话：**Gemini 用"空"和"圆"表达友好，Antigravity 用"线"和"密"表达可信。**

---

## 2. 各自最值得抄的五个细节

**Gemini**

1. 输入框是页面主角：pill 形、浮起阴影、内部一行工具（附件 / 工具 / 模型选择 / 语音），高度够写三行。
2. 首屏只有一句问候，32–48px，姓名用渐变着色，其余文字全灰。
3. 卡片没有边框，靠 `#f0f4f9` 面色和底色区分层次。
4. 形状只有两档：纯文本，或者全圆角。没有 6/8/12 这种中间档——这条最狠，也最像 Gemini。
5. 渐变是"有方向的能量"，锐头柔尾，只指向注意力落点，从不铺满背景。

**Antigravity**

1. 结构即界面：左 Workspace、中 Inbox、右工作区，三栏只用 1px 线分隔，不叠卡片。
2. 任务状态用文字 + 小圆点（Running / Idle / Blocked），不用彩色徽章。
3. 列表行就是条目：标题 + 相对时间 + 两行摘要，操作 hover 才出现。
4. 空态极大：logo 居中、两三个按钮，剩下全黑，不做插画。
5. 等宽数字与 ID；分组标题 11px、字距放开，像仪表面板。

> 补充事实：Antigravity 2.29 已经把 Gemini 的对话壳搬进 IDE——输入框落到底部、顶部放问候语、默认 Google Sans 和 Onyx 深色主题。所以"混合"不是我拼出来的，是 Google 自己在收敛。

---

## 3. 结论：不要二选一，用一套骨架 + 双皮肤

| 页面 | 皮肤 | 理由 |
|---|---|---|
| 顾客端聊天、登录 | Gemini | 顾客买的不是功能，是"被理解" |
| 客服工作台 | Antigravity | 三栏高密度、多任务并行、长时间盯屏 |
| 管理后台（列表 / 表单 / 看板） | Gemini 的壳 + Antigravity 的密度 | 21 页数据页，纯 Gemini 会松到翻倍滚动 |
| 评测 / 轨迹 / 日志 | Antigravity | 天然是读代码和状态的场景 |

**为什么不全站 Gemini：** 你的后台有 21 个页面，Gemini 的行高、留白、大标题会把每页撑长 30–50%，表格一屏放不下 12 条。Gemini 的"空"是给单轮对话设计的，不是给数据表设计的。

**为什么不全站 Antigravity：** 顾客端是嵌在微信里的聊天，暗色会割裂；而且把顾客对话做成 IDE，等于告诉对方"你在跟机器打交道"。

**共用什么：** 间距阶、字阶、控件高度、网格，全部不动。皮肤只改五层：颜色、圆角、边框与阴影、字体、动效。这样 21 页不会重排，改动可回滚。

---

## 4. 提示词（可直接复制给 Agent）

### 4.1 Gemini 皮肤

```text
【角色】
你是资深设计工程师，负责一个 React 18 + Vite + TypeScript + antd 5 应用的视觉层重构。
只改样式，不改业务逻辑、路由、接口、组件层级。

【风格宣言】
界面不是容器，是对话的一部分。留白承担结构，圆角承担情绪，线只用来分工，不用来装饰。
颜色只出现在一个地方：用户此刻该看的地方。

【目标】
把 frontend/ 的视觉语言从「纸感画布 + 墨蓝 + 扁平」迁移到「冷白 + 光谱蓝 + 全圆角」，
参考 gemini.google.com 的静态气质，但保留现有信息架构与页面骨架。

【绝对不动】
- 侧栏 232、内容最大 1120 居中、页头 90、工具条位置
- 控件高度 32（表格行内小按钮 28）、表格行 53、列表每页 12
- 一屏一个主操作、卡片不套卡片、动作贴控件不贴标题
- 页面文案规则：只写操作、状态、数据、错误与硬约束

【只改这五层】
1. 颜色  2. 圆角  3. 边框与阴影  4. 字体与字重  5. 动效

【令牌：覆盖 frontend/src/styles/tokens.css 的 :root】
--c-canvas:      #f8fafd;   /* 冷白，比纯白低半档 */
--c-surface:     #ffffff;
--c-surface-2:   #f0f4f9;   /* 卡片/次级面，替代 1px 边框 */
--c-surface-3:   #e9eef6;   /* 表头 */
--c-ink:         #1f1f1f;
--c-ink-2:       #444746;
--c-ink-3:       #5f6368;
--c-ink-4:       #8e918f;
--c-line:        #e1e5ea;
--c-line-soft:   #eef1f5;
--c-accent:      #1a73e8;
--c-accent-deep: #174ea6;
--c-accent-soft: #e8f0fe;
--c-success:     #1e8e3e;  --c-success-soft: #e6f4ea;
--c-warn:        #b06000;  --c-warn-soft:    #fef7e0;
--c-danger:      #d93025;  --c-danger-soft:  #fce8e6;
--c-focus:       rgba(26,115,232,.35);

--g-spectrum: linear-gradient(102deg,#4285f4 0%,#9b72cb 44%,#d96570 72%,#f9ab00 100%);

--r-sm: 12px;   /* 按钮、输入、下拉、搜索 */
--r-md: 16px;   /* 卡片、面板 */
--r-lg: 24px;   /* 抽屉、大输入框、登录卡 */
--r-pill: 999px;

--sh-1: 0 1px 2px rgba(60,64,67,.08), 0 1px 3px rgba(60,64,67,.06);
--sh-2: 0 10px 30px -14px rgba(60,64,67,.28);
--dur: 240ms;
--ease: cubic-bezier(.2,0,0,1);

--font-sans: "Google Sans","Google Sans Flex","Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;
/* 中文没有 Google Sans 字形，会回落到 Noto/PingFang；英文数字走 Google Sans，混排字重只允许 400 / 500，不要 700。 */

【组件映射】
- 主按钮：实心 #1a73e8、白字、12 圆角、无阴影；hover 加深到 #1765cc，press 缩放到 .98。
- 次按钮：透明底、1px #e1e5ea、深灰字；hover 底色 #f0f4f9、边框消失。
- 输入框 / 搜索 / 下拉：12 圆角、1px #e1e5ea、白底；focus 时边框 #1a73e8 + 3px rgba 光晕。
- 卡片：16 圆角、无边框、白底，落在 #f8fafd 画布上；需要分组时用 #f0f4f9 面色，不要加边框。
- 表格：表头 #f0f4f9、无竖线、行间 1px #eef1f5；数字右对齐；首末列 24。
- 胶囊 / 筛选：999 圆角、白底 + 1px 线；选中态 #e8f0fe 底 + #1a73e8 字，不加粗。
- 抽屉：24 圆角（右侧抽屉只圆左侧）、--sh-2 单个阴影，不要叠两层。
- 消息气泡：顾客 #f0f4f9，AI #e8f0fe，人工 #1a73e8 白字；圆角 18，最大宽 74%。
- 状态：6px 圆点 + 13px 文字，不用整块彩色徽章。
- 空态：居中星芒图标（#g-spectrum 填色）+ 一句说明 + 最多三个 pill 建议，不放大插画。

【渐变三条规矩，违反即视为不合格】
1. 只允许出现在三处：AI 头像/星芒、生成中状态的进度或文字描边、登录页与空态的一处氛围光。
2. 不用于按钮填充、卡片背景、表头、表格行、批量图标染色。
3. 角度固定 102°，不做旋转；生成中只做 2s 一次 opacity .7→1 的呼吸。

【禁止】
玻璃拟态与背景模糊、大面积渐变底、6/8/10 混用圆角、整块彩色状态徽章、neon 描边、
emoji 当图标、卡片套卡片、叠两层投影、表格斑马纹 + 竖线网格、纯黑纯白直接对撞。

【做法】
1. 先只改 tokens.css，全站跑一遍，记录破版处（预计不超过 15 处）。
2. 精修三个参考页：/admin/orders、/admin/knowledge、/workbench，只改对应 css 与 ui.css。
3. antd 用 ConfigProvider 的 theme.token 对齐圆角、主色、字体，不改组件源码。
4. 再逐页铺开，一页只允许新增一个页面 css，控制在 150 行内。
5. 更新 DESIGN.md 的令牌表和验收项（圆角、阴影、字重）。

【验收】
npm run build 通过；1440/1600/1920 三档截图无横向滚动；
页面 CSS 无写死色值；正文对比度 ≥ 4.5:1、辅助文字 ≥ 3:1；
每屏一个主按钮；渐变只出现在规定三处。
```

### 4.2 Antigravity 皮肤

```text
【角色】
你是资深设计工程师，负责一个 React 18 + Vite + TypeScript + antd 5 应用的视觉层重构。
只改样式，不改业务逻辑、路由、接口、组件层级。

【风格宣言】
工具不需要被喜欢，需要被信任。界面越安静，状态越清楚。
线用来分工，不用来装饰；颜色只标记"现在在哪"。

【目标】
把 frontend/ 的视觉语言迁移到「近黑 + 细线 + 小圆角 + 等宽数字」的工程仪表面板气质，
参考 Antigravity Agent Manager 的三栏结构和状态表达。

【绝对不动】
- 三栏宽度 268 / 1fr / 316（≤1440 为 248 / 1fr / 296）
- 控件高度 32、表格行 53、列表每页 12
- 一屏一个主操作、卡片不套卡片
- 页面文案规则：只写操作、状态、数据、错误与硬约束

【只改这五层】
1. 颜色  2. 圆角  3. 边框与阴影  4. 字体与字重  5. 动效

【令牌：覆盖 frontend/src/styles/tokens.css 的 :root】
--c-canvas:      #131314;
--c-surface:     #1b1b1c;
--c-surface-2:   #202021;
--c-surface-3:   #262628;
--c-ink:         #e8eaed;
--c-ink-2:       #bdc1c6;
--c-ink-3:       #9aa0a6;
--c-ink-4:       #6b7075;
--c-line:        #2e2f31;
--c-line-soft:   #242526;
--c-line-strong: #3c4043;
--c-accent:      #8ab4f8;   /* 只做选中、链接、焦点 */
--c-accent-fill: #1a73e8;   /* 实心主按钮 */
--c-accent-soft: #1e2a3a;
--c-success:     #81c995;  --c-success-soft: #1e2b21;
--c-warn:        #fdd663;  --c-warn-soft:    #2e2818;
--c-danger:      #f28b82;  --c-danger-soft:  #2e1f1e;
--c-focus:       rgba(138,180,248,.40);

--r-sm: 8px;    /* 按钮、输入、下拉、搜索 */
--r-md: 12px;   /* 卡片、面板 */
--r-lg: 16px;   /* 抽屉 */
--r-pill: 999px;

--sh-1: none;
--sh-2: 0 0 0 1px #3c4043;   /* 浮层只加一圈线，不加投影 */
--dur: 120ms;
--ease: cubic-bezier(.2,0,0,1);

--font-sans: "Google Sans","Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;
--font-mono: "Google Sans Code","JetBrains Mono","Cascadia Code",ui-monospace,monospace;
/* 数字、金额、ID、时间一律等宽；分组标签 11px、letter-spacing .04em。 */

【组件映射】
- 主按钮：实心 #1a73e8、白字、8 圆角、无阴影；hover #1b66c9。
- 次按钮：透明底、1px #3c4043、#e8eaed 字；hover 底色 #262628。
- 输入框 / 搜索 / 下拉：8 圆角、1px #3c4043、#1b1b1c 底；focus 边框 #8ab4f8 + 2px 光晕，不做位移动画。
- 卡片：12 圆角、1px #2e2f31、无阴影、16 内边距；同屏卡片只在前一层用 #202021 区分。
- 表格：表头 #202021、行间 1px #242526、无竖线；行 hover #202021；数字等宽右对齐。
- 胶囊 / 筛选：999 圆角、透明底 + 1px 线；选中 #1e2a3a 底 + #8ab4f8 字。
- 抽屉：16 圆角（右侧抽屉只圆左侧）、1px #3c4043 边、无投影。
- 消息气泡：顾客 #202021、AI #1e2a3a、人工 #1a73e8 白字；圆角 12，最大宽 74%。
- 状态：6px 圆点 + 12px 文字（Running 蓝 / Blocked 黄 / Idle 灰 / Failed 红），纯文字，不用徽章。
- 空态：logo 居中 + 最多三个按钮，剩下留空，不放插画、不放渐变。

【禁止】
渐变与光斑、玻璃拟态、投影、6/10/14 混用圆角、整块彩色状态徽章、纯黑 #000、
行内竖线网格、斑马纹、拟物高光、emoji 当图标、彩色图标批量染色。

【做法】
1. 先只改 tokens.css，全站跑一遍，记录破版处。
2. 精修三个参考页：/workbench、/admin/customer、评测 Studio，只改对应 css 与 ui.css。
3. antd 用 ConfigProvider 的 theme.darkAlgorithm + token 对齐圆角、主色、字体，不改组件源码。
4. 逐页铺开，页面 CSS 控制在 150 行内。
5. 更新 DESIGN.md 的令牌表和验收项。

【验收】
npm run build 通过；1440/1600/1920 三档截图无横向滚动；
页面 CSS 无写死色值；正文对比度 ≥ 4.5:1；
任何页面不出现两处渐变；投影数量为 0（浮层用线不用影）。
```

---

## 5. 落地顺序

1. **先做 3 页定调**，不要全站开工。建议 `/admin/orders`（列表）、`/admin/knowledge`（内容卡）、`/workbench`（三栏）。这三页定了，剩下 18 页都是套模板。
2. **令牌先改，页面后改**。只换 tokens.css 就能看到 70% 的效果差异，剩下的 30% 在圆角和边框的显式声明里。
3. **先浅色，后暗色**。Gemini 皮肤是基线；Antigravity 皮肤只在工作台和评测区开一层，用 `[data-skin="dark"]` 挂在容器上，不做全站主题切换。
4. **截图比对**，每轮改完出一张 1440 全页图，和自己的上一版对比，不和 Gemini 原图比——比原图会越抄越偏。

### 5.1 变量契约（2026-12-05 已落地）

皮肤不是一组选择器，是一组变量值。三条硬规则：

1. 十六进制、rgba、阴影、圆角字面量只允许出现在 `frontend/src/styles/tokens.css` 的变量声明里。
2. 页面 CSS 只写 `var(--…)`；缺档位就先加变量，不在页面里写值。
3. 一套变量名，两套值：纸感在 `:root`，冷白在 `html[data-skin="gemini"]` 作用域。换皮肤 = 换那 40 个值，不碰结构。

已落地：

- `styles/tokens.css`：新增语义槽位（主色三态、占位符、悬停底、分段底、提示条、状态文字、两级阴影、光谱、氛围光）与 `--auth-*` 尺寸槽位；冷白块从第 221 行起。
- `theme/skin.ts`：`?skin=` 只做预览不写偏好；账号菜单里的切换写 `localStorage`；挂载点是 `<html data-skin>`。
- `styles/skin-gemini.css`：只留变量表达不了的结构（品牌权重、标题字重、过渡、聚焦态），零色值。
- `pages/login.css`、`styles.css`：登录页字面量全部改成 `var()`，纸感渲染不变。

验收：`npm run build` 通过；`login.css` 与 `skin-gemini.css` 的十六进制计数为 0。

## 6. 需要你确认的两件事

1. 顾客端要不要跟着变暗？企微内嵌场景是白底，暗色会割裂；我倾向顾客端固定浅色。
2. 能不能接受"取消卡片边框、改用面色分层"？表格必须保留横向细线，否则 12 列的订单页会散。

## 7. 参考

- Gemini 视觉语言官方说明：https://design.google/library/gemini-ai-visual-design
- Gemini 网页版设计令牌拆解（全圆角规则、pill 输入框尺寸）：https://www.shadcn.io/design/gemini
- Antigravity Agent Manager 三栏与状态：https://betterstack.com/community/guides/ai/antigravity-ai-ide/
- Antigravity 2.29 改用底部输入框 + 顶部问候 + Onyx 主题：https://pcnews.ru/top/news/day/krupnoe_obnovlenie_google_antigravity_remote_agents_voice_mode_i_novyj_dizajn-1854181.html
