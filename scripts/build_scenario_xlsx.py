# -*- coding: utf-8 -*-
"""生成「场景 × 诉求」清单 Excel（v0）。

单 sheet，纯表格：编号 / 用户 / 场景（触发） / 诉求（他想要什么）。
"""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

ROWS = [
    ("C1", "客户", "打开对话先问「有人吗」「在吗」", "想在 2 秒内确认有人在线，并知道能问什么"),
    ("C2", "客户", "说要「转人工」或投诉", "想马上找到真人负责，不想把问题再讲一遍"),
    ("C3", "客户", "出行前后想知道订单到哪一步", "想一眼看到当前状态和接下来要做什么"),
    ("C4", "客户", "提交退款后迟迟没到账", "想知道卡在哪一步、还要等多久"),
    ("C5", "客户", "想退但不确定能退多少", "想 1 分钟内知道能不能退、扣多少、依据哪条"),
    ("C6", "客户", "明确符合退改规则，要求退款", "想当场退掉，不用等人工"),
    ("C7", "客户", "有特殊理由（生病/暴雨/已消费）想退", "想有人听完我的情况并给一个可能的方案"),
    ("C8", "客户", "出行计划变了，想换期", "想知道能不能改、怎么改、要不要补钱"),
    ("C9", "客户", "下单前/出行前想确认产品细节", "想确认含不含餐、几点集合、孩子要不要买票、还有没有位"),
    ("C10", "客户", "周末想带家人出去，但没想好去哪", "想要 2–3 个符合我条件的选项和推荐理由"),
    ("C11", "客户", "需要发票或用优惠券", "想知道怎么开、怎么用、在哪里点"),
    ("C12", "客户", "天气突变，担心行程取消", "想知道会不会取消、能不能全退"),
    ("C13", "客户", "在天天周末问了本地宝的政务问题", "想直接拿到对的入口，而不是被踢来踢去"),
    ("K1", "客服同事", "接手一个转过来的人工会话", "想 10 秒内看懂客户问过什么、卡在哪、我该做什么"),
    ("K2", "客服同事", "要回复客户", "想要一句能直接用的话，不用自己组织"),
    ("K3", "客服同事", "判断客户符合退款条件", "想一键退掉，并且留下可追溯的记录"),
    ("K4", "客服同事", "一批退款卡在审核、临近出行", "想一次催完，不用一个个私聊"),
    ("K5", "客服组长", "抽查一段时间内的服务质量", "想快速找到有问题的会话和差评原因"),
    ("P1", "项目部", "想知道最近哪个产品问题最多", "想看排行，但要分得清「卖得多」还是「真有问题」"),
    ("P2", "项目部", "想知道问题出在哪个环节", "想看到问题类型分布和归因（信息缺 / 履约差 / 口径不清 / 系统故障）"),
    ("P3", "项目部", "退改争议反复出现", "想知道争议集中在哪些条款、哪些产品"),
    ("E1", "编辑部", "想知道用户问了但答不上来的事", "想拿到未被满足的问题清单，可按城市切"),
    ("E2", "编辑部", "想知道哪个城市用户更活跃", "想看分城市的使用情况与未满足情况"),
    ("E3", "编辑部", "想知道该补什么内容", "想看有问无答、答了不解决的缺口"),
    ("E4", "编辑部", "担心内容过期还在被引用", "想知道哪些过期内容还在被问"),
]

HEADERS = ["编号", "用户", "场景（什么时候 / 发生什么）", "诉求（他真正想要什么）"]

NAVY = "1F3864"
ZEBRA = "EFF3FA"
GREY = "D9D9D9"

wb = Workbook()
ws = wb.active
ws.title = "场景×诉求"
ws.sheet_properties.tabColor = NAVY

# 表头
ws.append(HEADERS)
for col in range(1, len(HEADERS) + 1):
    cell = ws.cell(row=1, column=col)
    cell.font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
ws.row_dimensions[1].height = 30

# 数据
thin = Side(style="thin", color=GREY)
border = Border(left=thin, right=thin, top=thin, bottom=thin)
for i, row in enumerate(ROWS, start=2):
    ws.append(list(row))
    for col in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=i, column=col)
        cell.font = Font(name="微软雅黑", size=10)
        cell.border = border
        cell.alignment = Alignment(
            vertical="top",
            horizontal="center" if col <= 2 else "left",
            wrap_text=True,
        )
        if i % 2 == 0:
            cell.fill = PatternFill("solid", fgColor=ZEBRA)
    ws.row_dimensions[i].height = 34

# 列宽
for col, width in zip("ABCD", (8, 12, 40, 56)):
    ws.column_dimensions[col].width = width

# 冻结首行 + 筛选
ws.freeze_panes = "A2"
ws.auto_filter.ref = f"A1:D{len(ROWS) + 1}"

# 打印设置
ws.page_setup.orientation = "landscape"
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 0
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.print_title_rows = "1:1"

out = r"C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\docs\scenarios-v0.xlsx"
wb.save(out)
print("saved:", out)
print("rows:", len(ROWS), "cols:", len(HEADERS))
