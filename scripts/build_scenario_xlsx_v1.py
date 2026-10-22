# -*- coding: utf-8 -*-
"""生成「场景清单（完整版）v1」Excel：13 列场景表 + 权限说明 + 假设台账 + 访谈提纲。"""

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule
from openpyxl.utils import get_column_letter

# ID, 用户, 场景, 诉求, 现在怎么做, 现在花多久, 日均频次, 期望结果, 需要的能力, 权限, 责任人, MVP, 备注
ROWS = [
    ("C1", "客户", "打开对话先问「有人吗」「在吗」", "想在 2 秒内确认有人在线，并知道能问什么",
     "等人工接起", "30s–3min", "", "2s 内确认在线 + 3 个高频入口", "规则命中，不调模型", "L0", "客服部", "是", "占比待抽样"),
    ("C2", "客户", "说要「转人工」或投诉", "想马上找到真人负责，不想把问题再讲一遍",
     "人工接起", "即时–排队", "", "直接转接、不问原因、带上下文摘要", "转接 + 摘要", "L0", "客服部", "是", ""),
    ("C3", "客户", "出行前后想知道订单到哪一步", "想一眼看到当前状态和接下来要做什么",
     "切后台查 + 口头解释", "40–90s", "", "状态 + 下一步 + 更新时间", "查订单", "L0", "客服部", "是", "需订单绑定"),
    ("C4", "客户", "提交退款后迟迟没到账", "想知道卡在哪一步、还要等多久",
     "切两处查 + 口头解释", "40–90s", "", "退款状态 + 金额或审核中 + 预计到账", "查退款", "L0", "客服部", "是", "金额缺失不得猜"),
    ("C5", "客户", "想退但不确定能退多少", "1 分钟内知道能不能退、扣多少、依据哪条",
     "查政策 + 手算", "3–5min", "", "条款原文 + 扣费明细 + 出处", "规则检索 + 计算", "L0", "客服部", "是", "费率表待财务确认"),
    ("C6", "客户", "明确符合退改规则，要求退款", "想当场退掉，不用等人工",
     "判断后手动退", "3–5min", "", "金额快照 → 客户确认 → 当场退", "查 + 算 + 写 + 门禁", "L2", "客服部 + 财务", "是", "单笔上限待定"),
    ("C7", "客户", "有特殊理由（生病/暴雨/已消费）想退", "想有人听完我的情况并给一个可能的方案",
     "转人工判断", "5–15min", "", "解释条款 + 说明可申请 + 转人工", "转接 + 材料清单", "L3", "客服部", "是", "不硬顶，也不承诺"),
    ("C8", "客户", "出行计划变了，想换期", "想知道能不能改、怎么改、要不要补钱",
     "查位 + 改单", "5min", "", "规则解释 + 可改入口", "查 + 引导", "L0", "客服部", "是", "V1 不代办改期"),
    ("C9", "客户", "下单前/出行前想确认产品细节", "想确认含不含餐、几点集合、孩子要不要买票、还有没有位",
     "翻详情页 + 问同事", "1–3min", "", "卡片式事实 + 更新时间", "查产品/余位", "L0", "客服部", "是", "字段依赖后台"),
    ("C10", "客户", "周末想带家人出去，但没想好去哪", "想要 2–3 个符合我条件的选项和推荐理由",
     "凭经验推荐", "3–8min", "", "3 条候选 + 每条一句理由 + 可售状态", "条件筛选 + 排序", "L0", "项目部", "否", "依赖人群/价格/距离标签"),
    ("C11", "客户", "需要发票或用优惠券", "想知道怎么开、怎么用、在哪里点",
     "说规则 + 给入口", "1–2min", "", "规则 + 可点击入口", "规则检索", "L0", "客服部", "否", ""),
    ("C12", "客户", "天气突变，担心行程取消", "想知道会不会取消、能不能全退",
     "查政策 + 请示", "5–10min", "", "条款 + 预案 + 转人工", "规则 + 转接", "L3", "客服部", "否", "天气类时效敏感"),
    ("C13", "客户", "在天天周末问了本地宝的政务问题", "想直接拿到对的入口，而不是被踢来踢去",
     "人工解释或转", "2–5min", "", "识别跨线 + 给本地宝入口 / 转人工", "业务线路由", "L0", "客服部", "否", "不许跨库硬答"),
    ("K1", "客服同事", "接手一个转过来的人工会话", "想 10 秒内看懂客户问过什么、卡在哪、我该做什么",
     "翻聊天记录 + 重问客户", "2–5min", "", "自动摘要（意图/订单/已答/失败原因）", "摘要生成", "L0", "客服部", "是", "目标：不重问订单号"),
    ("K2", "客服同事", "要回复客户", "想要一句能直接用的话，不用自己组织",
     "手打", "1–3min", "", "2 个候选话术，可一键发送", "话术生成 + 模板", "L0", "客服部", "否", "需禁语过滤"),
    ("K3", "客服同事", "判断客户符合退款条件", "想一键退掉，并且留下可追溯的记录",
     "到后台手动退", "3–5min", "", "一键退款（带门禁与审计）", "写操作", "L2", "客服部 + 财务", "否", "与 C6 同一能力"),
    ("K4", "客服同事", "一批退款卡在审核、临近出行", "想一次催完，不用一个个私聊",
     "逐个私聊", "10–30min/批", "", "一键催办 + 状态回写", "写操作", "L1", "客服部", "否", "需频控与模板"),
    ("K5", "客服组长", "抽查一段时间内的服务质量", "想快速找到有问题的会话和差评原因",
     "翻记录人工听", "30min+/次", "", "自动打标 + 差评会话直达", "质检辅助", "L0", "客服组长", "否", ""),
    ("P1", "项目部", "想知道最近哪个产品问题最多", "想看排行，但要分得清「卖得多」还是「真有问题」",
     "无人统计 / 靠感觉", "—", "", "产品咨询密度排行（会话÷订单）", "标签聚合", "L0", "项目部", "否", "需归因码"),
    ("P2", "项目部", "想知道问题出在哪个环节", "想看到问题类型分布和归因",
     "找客服口头问", "半天", "", "问题类型分布 + 归因 TOP3", "标签聚合", "L0", "项目部", "否", "归因码：信息缺/履约差/口径不清/系统故障"),
    ("P3", "项目部", "退改争议反复出现", "想知道争议集中在哪些条款、哪些产品",
     "无", "—", "", "争议类型分布 + 涉及条款", "标签聚合", "L0", "项目部 + 客服部", "否", ""),
    ("E1", "编辑部", "想知道用户问了但答不上来的事", "想拿到未被满足的问题清单，可按城市切",
     "客服口头反馈", "—", "", "未满足问题清单（可按城市切）", "未满足标记 + 聚类", "L0", "各城市编辑部", "否", "不是「问得多」而是「没满足」"),
    ("E2", "编辑部", "想知道哪个城市用户更活跃", "想看分城市的使用情况与未满足情况",
     "无", "—", "", "分城市会话量 / 独立用户 / 未满足率", "标签聚合", "L0", "各城市编辑部", "否", ""),
    ("E3", "编辑部", "想知道该补什么内容", "想看有问无答、答了不解决的缺口",
     "无", "—", "", "缺口清单 + 建议选题", "检索日志 + 覆盖比对", "L0", "各城市编辑部", "否", ""),
    ("E4", "编辑部", "担心内容过期还在被引用", "想知道哪些过期内容还在被问",
     "无", "—", "", "过期内容命中清单 + 待核验任务", "时效字段 + 命中统计", "L0", "各城市编辑部", "否", "S1/S2/S3 分级"),
]

HEADERS = ["编号", "用户", "场景（什么时候 / 发生什么）", "诉求（他真正想要什么）",
           "现在怎么做", "现在花多久", "日均频次", "期望结果", "需要的能力",
           "权限级别", "责任人", "MVP", "备注 / 待验证"]

WIDTHS = [7, 11, 30, 36, 26, 11, 9, 34, 20, 9, 16, 7, 26]

NAVY = "1F3864"
ZEBRA = "EFF3FA"
GREY = "D9D9D9"
WARN = "FFF2CC"

wb = Workbook()

# ---------- Sheet 1 场景清单 ----------
ws = wb.active
ws.title = "场景清单"
ws.sheet_properties.tabColor = NAVY

ws.append(HEADERS)
for c in range(1, len(HEADERS) + 1):
    cell = ws.cell(row=1, column=c)
    cell.font = Font(name="微软雅黑", size=10.5, bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
ws.row_dimensions[1].height = 34

thin = Side(style="thin", color=GREY)
border = Border(left=thin, right=thin, top=thin, bottom=thin)

for i, row in enumerate(ROWS, start=2):
    ws.append(list(row))
    for c in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=i, column=c)
        cell.font = Font(name="微软雅黑", size=10)
        cell.border = border
        cell.alignment = Alignment(
            vertical="top",
            horizontal="center" if c in (1, 2, 6, 7, 10, 12) else "left",
            wrap_text=True,
        )
        if i % 2 == 0:
            cell.fill = PatternFill("solid", fgColor=ZEBRA)
    ws.row_dimensions[i].height = 40

for idx, w in enumerate(WIDTHS, start=1):
    ws.column_dimensions[get_column_letter(idx)].width = w

last = len(ROWS) + 1
ws.freeze_panes = "C2"
ws.auto_filter.ref = f"A1:M{last}"

# 权限级别/MVP 下拉
dv_perm = DataValidation(type="list", formula1='"L0,L1,L2,L3"', allow_blank=False,
                         showErrorMessage=True, errorTitle="权限级别",
                         error="只能填 L0 / L1 / L2 / L3")
ws.add_data_validation(dv_perm)
dv_perm.add(f"J2:J{last}")

dv_mvp = DataValidation(type="list", formula1='"是,否,待定"', allow_blank=True,
                        showErrorMessage=True, errorTitle="MVP",
                        error="只能填 是 / 否 / 待定")
ws.add_data_validation(dv_mvp)
dv_mvp.add(f"L2:L{last}")

# L2 / L3 高亮
ws.conditional_formatting.add(
    f"J2:J{last}",
    CellIsRule(operator="equal", formula=['"L2"'], fill=PatternFill("solid", fgColor=WARN)))
ws.conditional_formatting.add(
    f"J2:J{last}",
    CellIsRule(operator="equal", formula=['"L3"'], fill=PatternFill("solid", fgColor="FCE4D6")))

ws.page_setup.orientation = "landscape"
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 0
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.print_title_rows = "1:1"

# ---------- Sheet 2 权限级别 ----------
ws2 = wb.create_sheet("权限级别说明")
ws2.sheet_properties.tabColor = "8EA9DB"
h2 = ["级别", "含义", "典型动作", "授权方式", "硬约束"]
ws2.append(h2)
for row in [
    ("L0", "只读", "查订单、查产品、查政策、查退款进度", "仅身份绑定校验", "必须绑定订单或手机号后才返回订单字段"),
    ("L1", "可逆写（低风险）", "补发凭证、修改联系人、催办提醒", "客户一次确认", "幂等 + 审计；失败可重试"),
    ("L2", "门禁写（规则可判）", "规则明确的退款、改期、部分退", "客户确认金额 + 内部额度授权",
     "幂等 / 退款前校验 / 金额上限 / 熔断 / 规则快照 / 审计，六项缺一不可"),
    ("L3", "人工专属", "赔付、特殊申诉、合并退、已消费争议", "工单 + 主管审批，bot 只备料", "bot 不得输出结论性承诺"),
]:
    ws2.append(list(row))

for c in range(1, 6):
    cell = ws2.cell(row=1, column=c)
    cell.font = Font(name="微软雅黑", size=10.5, bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
for r in range(2, 6):
    for c in range(1, 6):
        cell = ws2.cell(row=r, column=c)
        cell.font = Font(name="微软雅黑", size=10)
        cell.border = border
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws2.row_dimensions[r].height = 52
ws2.row_dimensions[1].height = 28
for idx, w in enumerate([8, 18, 34, 28, 46], start=1):
    ws2.column_dimensions[get_column_letter(idx)].width = w
ws2.freeze_panes = "A2"

# ---------- Sheet 3 待验证假设 ----------
ws3 = wb.create_sheet("待验证假设")
ws3.sheet_properties.tabColor = "A9D08E"
h3 = ["编号", "假设", "验证方法", "若不成立的影响", "验证结论（待填）", "负责人（待填）", "截止（待填）"]
ws3.append(h3)
for row in [
    ("V-01", "退款/退改类会话占比 ≥30%", "抽 50 条真实会话打标", "MVP 重心从退款转向产品查询", "", "", ""),
    ("V-02", "单次订单查询平均耗时 40–90 秒", "陪岗计时 20 次", "提效目标需重设", "", "", ""),
    ("V-03", "「有人吗 / 转人工」类占比 ≥15%", "抽样打标", "服务确认通道优先级下调", "", "", ""),
    ("V-04", "可直退（规则明确）占退款申请 ≥40%", "退款工单分类统计", "L2 直退价值下降，重心转助手", "", "", ""),
    ("V-05", "客服部接受「一键批准」而非审批流", "与客服部负责人确认", "L2 退回 L3，全部人工执行", "", "", ""),
]:
    ws3.append(list(row))

for c in range(1, 8):
    cell = ws3.cell(row=1, column=c)
    cell.font = Font(name="微软雅黑", size=10.5, bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
for r in range(2, 7):
    for c in range(1, 8):
        cell = ws3.cell(row=r, column=c)
        cell.font = Font(name="微软雅黑", size=10)
        cell.border = border
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws3.row_dimensions[r].height = 38
for idx, w in enumerate([8, 40, 30, 36, 24, 16, 14], start=1):
    ws3.column_dimensions[get_column_letter(idx)].width = w
ws3.freeze_panes = "A2"

# ---------- Sheet 4 访谈提纲 ----------
ws4 = wb.create_sheet("访谈提纲")
ws4.sheet_properties.tabColor = "FFD966"
ws4.append(["#", "问题（D1 陪岗/访谈用）", "记录", "追问点"])
for row in [
    (1, "昨天你处理最多的一件事是什么？做一次要切几个系统、花多久？", "", "具体到系统名与分钟数"),
    (2, "哪一类问题你最不想接？为什么？", "", "是太难、太烦、还是没权限"),
    (3, "有没有哪次是「明明能退，但流程太麻烦最后没退成 / 客户跑了」？", "", "退改流程的真实断点"),
    (4, "客户最常问、但你手上没有准确答案的是什么？", "", "内容缺口与时效问题"),
    (5, "如果给你一个能直接查单 + 直接退的助手，你最担心什么？", "", "权限、责任、背锅风险"),
]:
    ws4.append(list(row))

for c in range(1, 5):
    cell = ws4.cell(row=1, column=c)
    cell.font = Font(name="微软雅黑", size=10.5, bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
for r in range(2, 7):
    for c in range(1, 5):
        cell = ws4.cell(row=r, column=c)
        cell.font = Font(name="微软雅黑", size=10)
        cell.border = border
        cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws4.row_dimensions[r].height = 40
for idx, w in enumerate([5, 52, 44, 26], start=1):
    ws4.column_dimensions[get_column_letter(idx)].width = w
ws4.freeze_panes = "A2"

out = r"C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\docs\scenarios-v1.xlsx"
wb.save(out)
print("saved:", out)
print("sheets:", wb.sheetnames, "scenario rows:", len(ROWS))
