from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .agent.tools import build_ticket_content, get_rule
from .db import Base, SessionLocal, engine, ensure_schema
from .showcase_accounts import SHOWCASE_ACCOUNTS, SHOWCASE_PASSWORD
from .permissions import clean_permissions, defaults_for
from .eval_engine.contracts import default_evaluators
from .models import (
    AppSetting,
    ChatSession,
    ConversationMessage,
    EvalDataset,
    EvalEvaluator,
    EvalExample,
    EvalExampleVersion,
    Order,
    PlatformRule,
    Product,
    ProductAvailability,
    RefundRule,
    RescheduleRule,
    Ticket,
    User,
)
from .security import hash_password
from .seed_knowledge import seed_knowledge
from .seed_problem_examples import seed_problem_examples
from .services.conversations import progress_summary_for, sync_ticket_assignee
from .services.rules import quote_refund
from .services.settings import get_setting, set_setting
from .services.signals import backfill_signals, ensure_default_signal_rules
from .services.tickets import create_ticket, transition_ticket

PASSWORD = SHOWCASE_PASSWORD


def _travel(days: int = 0, hours: int = 0, at_ten: bool = False) -> datetime:
    now = datetime.utcnow()
    if at_ten:
        base = now.replace(hour=10, minute=0, second=0, microsecond=0)
        return base + timedelta(days=days)
    return now + timedelta(days=days, hours=hours)


# 规则生效期：开发库演示数据统一覆盖到 2030 年，保证报价能取到有效规则。
RULE_EFFECTIVE_FROM = datetime(2026, 1, 1)
RULE_EFFECTIVE_TO = datetime(2030, 12, 31)

# 工作台 4 段演示会话：按「顾客/客服的真实打字节奏」拆成短气泡，gap 是与上一条的间隔秒数。
# 对话内容是演示数据，订单、金额、工单状态要和下面的 tickets 对得上。
SHOWCASE_CONVERSATIONS: dict[str, list[tuple[str, str, int]]] = {
    "S-showcase-1040": [
        ("user", "明天10点的动物园票", 0),
        ("user", "去不了了，能退吗", 7),
        ("bot", "可以，我先帮您查一下订单", 6),
        ("bot", "手机号和订单号发我一下？", 2),
        ("user", "13800008821", 18),
        ("user", "订单8821", 4),
        ("bot", "查到订单 8821 了，这单可退 128，不收手续费", 7),
        ("bot", "审核通过后一般 1-3 个工作日原路退回", 2),
        ("bot", "要现在帮您提交吗？", 2),
        ("user", "提交吧", 9),
        ("bot", "好了，退款申请已经交上去了，有进展我跟您说", 6),
    ],
    "S-showcase-1041": [
        ("user", "临时有事，博物馆的票能退吗", 0),
        ("bot", "我帮您查一下，手机号和订单号发我", 7),
        ("user", "13900008790", 16),
        ("user", "8790", 3),
        ("bot", "查到订单了，博物馆特展票 1 张，12 月 11 日上午 10 点。现在退要收 70% 手续费，开演前 2 小时就截止了", 8),
        ("bot", "规则我这边改不了，先帮您问下领导", 3),
        # 顾客追问 + 不满词：让这条样例命中重复提问与负面情绪信号。
        ("user", "我都问几遍了，博物馆的票到底能不能退？", 25),
        ("user", "一直踢皮球，我要投诉！", 9),
    ],
    "S-showcase-1042": [
        ("user", "孩子发烧了，明天真去不了", 0),
        ("user", "能全退吗", 6),
        ("bot", "先别着急，我帮您查一下。手机号和订单号发我", 8),
        ("user", "13700008764", 18),
        ("user", "8764", 3),
        ("bot", "查到了，这个产品退款要证明材料，比如就诊记录、就医付款凭证", 9),
        ("bot", "您方便拍给我吗？", 2),
        ("user", "就诊记录和缴费单都拍好了，发你哈", 35),
        ("bot", "收到，材料我连同情况说明一起交上去", 8),
        ("bot", "有进展我跟您说", 2),
    ],
    "S-showcase-1039": [
        ("user", "这个票我不想去了，帮我退了吧", 0),
        ("bot", "好的，手机号和订单号发我一下", 6),
        ("user", "13600008712", 20),
        ("user", "8712", 3),
        ("bot", "查到订单 8712 了，可退 38 元，确认的话回我「确认退款」", 7),
        ("user", "确认退款", 10),
        ("bot", "行，退款申请提交了，后面有进展我联系您", 5),
    ],
}

# (产品名, 分类, 描述, 政策原文, 退款窗口小时, 费率, 是否要材料, 材料类型, 入园方式, 是否需预约)
PRODUCT_SPECS = [
    ("市动物园成人票", "ticket", "周末亲子票", "出行前 24 小时可退，手续费 0；出行前 2 小时内不可退。", 24, 0.0, False, [], "刷身份证入园", False),
    ("博物馆特展票", "ticket", "限时特展", "出行前 2 小时可退，收取 70% 手续费。", 2, 0.7, False, [], "出示电子二维码入园", True),
    ("温泉一日游", "travel", "含接送", "出行前 48 小时内不可退；病假、天气等例外需提供证明材料。", 48, 1.0, True, ["就诊记录", "就医付款凭证"], "凭短信凭证到集合点入园", True),
    ("海洋馆亲子票", "ticket", "一大一小", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "刷身份证入园", False),
    ("植物园门票", "ticket", "春季花展", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "扫码入园", False),
    ("古镇夜游票", "ticket", "含灯光秀", "出行前 12 小时可退，收取 20% 手续费。", 12, 0.2, False, [], "出示二维码入园", False),
    ("山地缆车票", "ticket", "往返索道", "出行前 24 小时可退，收取 30% 手续费。", 24, 0.3, False, [], "凭订单短信换票入园", False),
    ("儿童乐园通票", "ticket", "全天畅玩", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "扫码入园", False),
    ("美术馆双人票", "ticket", "双人联票", "出行前 48 小时可退，收取 20% 手续费。", 48, 0.2, False, [], "出示二维码入园", True),
    ("动物园年卡", "ticket", "一年内不限次", "出行前 72 小时可退，收取 5% 手续费。", 72, 0.05, False, [], "刷身份证入园", False),
    ("水上乐园票", "ticket", "夏季限定", "出行前 24 小时可退，收取 30% 手续费。", 24, 0.3, False, [], "扫码入园", False),
    ("科技馆门票", "ticket", "含互动展", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "刷身份证入园", False),
    ("森林公园门票", "ticket", "含观光车", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "扫码入园", False),
    ("海洋馆夜场票", "ticket", "夜宿活动", "出行前 12 小时可退，收取 20% 手续费。", 12, 0.2, False, [], "凭短信凭证入场", True),
    ("古镇民宿一晚", "travel", "含早餐", "出行前 72 小时可退，收取 20% 手续费。", 72, 0.2, False, [], "凭身份证办理入住", False),
    ("农家乐采摘票", "ticket", "含两斤水果", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "凭订单短信入园", False),
    ("亲子研学半日营", "travel", "含导师与材料", "出行前 48 小时可退；病假等例外需提供证明材料。", 48, 0.3, True, ["就诊记录", "就医付款凭证"], "集合点签到入园", True),
    ("温泉夜场票", "ticket", "晚间场次", "出行前 24 小时可退，收取 50% 手续费。", 24, 0.5, False, [], "凭短信凭证入场", False),
    ("博物馆亲子票", "ticket", "一大一小", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "出示二维码入园", True),
    ("景区联票", "ticket", "含三个景点", "出行前 48 小时可退，收取 20% 手续费。", 48, 0.2, False, [], "扫码入园", False),
]

# 平台规则：跨产品共用的退款口径（演示「多久到账/退到哪」）。
PLATFORM_RULE_SPECS = [
    ("refund", "refund_arrival_text", "退款审核通过后 1-3 个工作日原路退回"),
    ("refund", "refund_destination_text", "原支付渠道退回（微信、支付宝或银行卡）"),
]

# 售前字段（示例数据 · 非实测）：与 PRODUCT_SPECS 按下标对齐。
# (区域, 是否室内, 适合人群, 主题标签)
PRESALE_META = [
    ("南山区", False, ["亲子", "全家", "朋友"], ["动物", "亲子", "户外"]),
    ("福田区", True, ["亲子", "情侣", "朋友", "老人"], ["展览", "文化", "室内"]),
    ("大鹏新区", True, ["情侣", "老人", "全家"], ["温泉", "休闲"]),
    ("南山区", True, ["亲子", "全家"], ["海洋", "亲子", "室内"]),
    ("罗湖区", False, ["亲子", "老人", "朋友"], ["自然", "花展", "户外"]),
    ("龙岗区", False, ["情侣", "朋友", "全家"], ["夜游", "古镇", "文化"]),
    ("盐田区", False, ["朋友", "情侣", "全家"], ["自然", "缆车", "户外"]),
    ("宝安区", False, ["亲子", "全家"], ["乐园", "亲子", "户外"]),
    ("福田区", True, ["情侣", "朋友", "老人"], ["展览", "艺术", "室内"]),
    ("南山区", False, ["亲子", "全家"], ["动物", "年卡", "亲子"]),
    ("龙岗区", False, ["亲子", "朋友", "情侣"], ["水上乐园", "亲子", "夏日"]),
    ("福田区", True, ["亲子", "朋友", "学生"], ["科技", "互动", "室内"]),
    ("大鹏新区", False, ["全家", "老人", "朋友"], ["自然", "森林", "户外"]),
    ("南山区", True, ["情侣", "朋友", "亲子"], ["海洋", "夜游", "室内"]),
    ("龙岗区", True, ["情侣", "全家", "老人"], ["民宿", "古镇", "住宿"]),
    ("宝安区", False, ["亲子", "全家"], ["采摘", "亲子", "户外"]),
    ("南山区", True, ["亲子"], ["研学", "亲子", "室内"]),
    ("大鹏新区", True, ["情侣", "朋友", "全家"], ["温泉", "夜游", "休闲"]),
    ("福田区", True, ["亲子", "全家"], ["展览", "亲子", "室内"]),
    ("南山区", False, ["全家", "朋友"], ["联票", "自然", "户外"]),
]

# 广州等外地产品：示例数据 · 非真实产品/价格/库存，仅用于多城售前推荐演示。
# (产品名, 分类, 描述, 政策原文, 退款窗口小时, 费率, 是否要材料, 材料类型,
#  入园方式, 是否需预约, 示例价格, 城市, 区域, 是否室内, 适合人群, 主题标签)
CITY_PRODUCT_SPECS = [
    ("广州塔观光票", "ticket", "登塔观光+观景台", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "刷身份证登塔", False, 150.0, "广州", "海珠区", False, ["情侣", "朋友", "全家"], ["地标", "夜景", "观光"]),
    ("长隆野生动物世界票", "ticket", "含小火车", "出行前 48 小时可退，收取 20% 手续费。", 48, 0.2, False, [], "刷身份证入园", True, 260.0, "广州", "番禺区", False, ["亲子", "全家", "朋友"], ["动物", "亲子", "乐园"]),
    ("广东省博物馆门票", "ticket", "常设展+特展", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "出示预约码入馆", True, 30.0, "广州", "天河区", True, ["亲子", "情侣", "朋友", "老人"], ["展览", "文化", "室内"]),
    ("正佳极地海洋世界票", "ticket", "含企鹅馆", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "扫码入园", False, 180.0, "广州", "天河区", True, ["亲子", "情侣", "全家"], ["海洋", "亲子", "室内"]),
    ("沙面建筑漫步游", "travel", "含讲解", "出行前 24 小时可退，收取 30% 手续费。", 24, 0.3, False, [], "集合点签到", True, 50.0, "广州", "荔湾区", False, ["情侣", "朋友", "老人"], ["建筑", "拍照", "户外"]),
    ("珠江夜游船票", "ticket", "含夜景讲解", "出行前 12 小时可退，收取 20% 手续费。", 12, 0.2, False, [], "凭订单短信换票", False, 130.0, "广州", "越秀区", False, ["情侣", "朋友", "全家"], ["夜游", "游船", "夜景"]),
    ("白云山缆车票", "ticket", "往返缆车", "出行前 24 小时可退，收取 20% 手续费。", 24, 0.2, False, [], "扫码进站", False, 70.0, "广州", "白云区", False, ["朋友", "全家", "老人"], ["自然", "缆车", "户外"]),
    ("融创雪世界娱雪票", "ticket", "含装备租赁", "出行前 48 小时可退，收取 30% 手续费。", 48, 0.3, False, [], "凭身份证取装备", True, 280.0, "广州", "花都区", True, ["亲子", "朋友", "情侣"], ["滑雪", "乐园", "室内"]),
    ("岭南印象园门票", "ticket", "含民俗表演", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "扫码入园", False, 60.0, "广州", "番禺区", False, ["亲子", "老人", "全家"], ["文化", "古镇", "亲子"]),
    ("广州动物园门票", "ticket", "含熊猫馆", "出行前 24 小时可退，手续费 0。", 24, 0.0, False, [], "刷身份证入园", False, 40.0, "广州", "越秀区", False, ["亲子", "全家"], ["动物", "亲子", "户外"]),
    ("广州海洋馆门票", "ticket", "含海豚表演", "出行前 24 小时可退，收取 10% 手续费。", 24, 0.1, False, [], "扫码入园", False, 120.0, "广州", "天河区", True, ["亲子", "全家"], ["海洋", "亲子", "室内"]),
    ("广州塔旋转餐厅双人餐", "travel", "双人套餐", "出行前 72 小时可退，收取 20% 手续费。", 72, 0.2, False, [], "凭预约短信到店", True, 320.0, "广州", "海珠区", True, ["情侣", "朋友"], ["美食", "夜景", "室内"]),
]

# 额外 16 笔订单：(订单号, 产品下标, 手机号, 出行天数, 实付)
EXTRA_ORDER_SPECS = [
    ("8801", 4, "13500008801", 2, 66.0),
    ("8802", 5, "13500008802", 2, 88.0),
    ("8803", 6, "13500008803", 3, 120.0),
    ("8804", 7, "13500008804", 2, 99.0),
    ("8805", 8, "13500008805", 4, 150.0),
    ("8806", 9, "13500008806", 5, 199.0),
    ("8807", 10, "13500008807", 2, 168.0),
    ("8808", 11, "13500008808", 3, 60.0),
    ("8809", 12, "13500008809", 2, 40.0),
    ("8810", 13, "13500008810", 2, 128.0),
    ("8811", 14, "13500008811", 3, 328.0),
    ("8812", 15, "13500008812", 2, 58.0),
    ("8813", 16, "13500008813", 4, 198.0),
    ("8814", 17, "13500008814", 2, 138.0),
    ("8815", 18, "13500008815", 3, 80.0),
    ("8816", 19, "13500008816", 3, 110.0),
]

# 评测数据集与样例：唯一来源是 seed_eval_data.json，代码里不再另造一份数据。
EVAL_SEED_FILE = Path(__file__).with_name("seed_eval_data.json")


def _seed_eval_data(db: Session) -> tuple[int, int]:
    """写入评测数据集与用例（一场景一集 + 标签）；库里已有数据集就不重复写。返回（数据集数, 用例数）。"""
    if db.query(EvalDataset).count():
        return 0, 0
    data = json.loads(EVAL_SEED_FILE.read_text(encoding="utf-8"))
    datasets = data.get("datasets") or []
    examples = data.get("examples") or []

    for dataset in datasets:
        db.add(
            EvalDataset(
                id=str(dataset["id"]),
                name=str(dataset.get("name") or ""),
                description=str(dataset.get("description") or ""),
            )
        )
    db.flush()

    for example in examples:
        example_id = str(example["id"])
        row = EvalExample(
            id=example_id,
            dataset_id=str(example.get("dataset_id") or ""),
            name=str(example.get("name") or ""),
            goal=str(example.get("goal") or ""),
            difficulty=str(example.get("difficulty") or ""),
            risk=str(example.get("risk") or ""),
            source=str(example.get("source") or ""),
            source_session_id=str(example.get("source_session_id") or ""),
            creator=str(example.get("creator") or ""),
            created_label=str(example.get("created_at") or ""),
            version=str(example.get("version") or "v1.0"),
            prev_version=str(example.get("prev_version") or ""),
            input_payload=dict(example.get("input") or {}),
            expected_output=dict(example.get("expected_output") or {}),
            is_standard=bool(example.get("is_standard")),
            is_regression=bool(example.get("is_regression")),
            is_adversarial=bool(example.get("is_adversarial")),
        )
        db.add(row)
        db.flush()
        # 初始内容作为第一版存进版本表，版本历史从创建那一刻就有。
        db.add(
            EvalExampleVersion(
                example_id=example_id,
                version=row.version,
                note="首次创建",
                snapshot={
                    "name": row.name,
                    "goal": row.goal,
                    "dataset_id": row.dataset_id,
                    "difficulty": row.difficulty,
                    "risk": row.risk,
                    "source": row.source,
                    "source_session_id": row.source_session_id,
                    "creator": row.creator,
                    "input_payload": dict(row.input_payload or {}),
                    "expected_output": dict(row.expected_output or {}),
                    "is_standard": row.is_standard,
                    "is_regression": row.is_regression,
                    "is_adversarial": row.is_adversarial,
                },
            )
        )
    db.flush()
    return len(datasets), len(examples)


def _seed_evaluators(db: Session) -> int:
    """按当前基线重建内置评估器：删掉旧内置、补齐新内置，已有同 key 的更新定义。

    只动 ``creator='系统内置'`` 的行；用户自建评估器不碰。评估器名称、说明、rubric、
    维度、档位、挂载集以代码基线为准；用户设置的裁判模型/温度/示例保留。
    同 feedback_key 已被自定义评估器占用时跳过，避免唯一键冲突把启动打断。
    """
    items = {str(item["key"]): item for item in default_evaluators()}
    rows = db.query(EvalEvaluator).all()
    by_key = {row.key: row for row in rows}

    removed = 0
    for row in rows:
        if row.creator == "系统内置" and row.key not in items:
            db.delete(row)
            by_key.pop(row.key, None)
            removed += 1

    changed = 0
    for key, item in items.items():
        row = by_key.get(key)
        created = row is None
        if row is None:
            conflict = (
                db.query(EvalEvaluator)
                .filter(EvalEvaluator.feedback_key == str(item["feedback_key"]))
                .first()
            )
            if conflict is not None:
                continue
            row = EvalEvaluator(
                id=f"ev-{key}",
                key=key,
                creator="系统内置",
                version=int(item.get("version") or 1),
                enabled=bool(item.get("enabled", True)),
                judge_model=str(item.get("judge_model") or ""),
                judge_temperature=float(item.get("judge_temperature") or 0.0),
                judge_max_tokens=int(item.get("judge_max_tokens") or 0),
                few_shot=list(item.get("few_shot") or []),
            )
            db.add(row)
            by_key[key] = row
            changed += 1

        target_feedback = str(item.get("feedback_key") or "")
        feedback_conflict = (
            db.query(EvalEvaluator)
            .filter(
                EvalEvaluator.feedback_key == target_feedback,
                EvalEvaluator.id != row.id,
            )
            .first()
        )
        if feedback_conflict is not None:
            continue
        signature = (
            str(row.name or ""),
            str(row.description or ""),
            str(row.type or ""),
            str(row.feedback_key or ""),
            str(row.dimension or ""),
            str(row.level or ""),
            bool(row.critical),
            str(row.rubric or ""),
            list(row.criteria or []),
            str(row.code_key or ""),
            list(row.dataset_ids or []),
        )
        target = (
            str(item.get("name") or ""),
            str(item.get("description") or ""),
            str(item.get("type") or ""),
            str(item.get("feedback_key") or ""),
            str(item.get("dimension") or ""),
            str(item.get("level") or "assert"),
            bool(item.get("critical")),
            str(item.get("rubric") or ""),
            list(item.get("criteria") or []),
            str(item.get("code_key") or ""),
            list(item.get("dataset_ids") or []),
        )
        if signature == target:
            continue
        (
            row.name,
            row.description,
            row.type,
            row.feedback_key,
            row.dimension,
            row.level,
            row.critical,
            row.rubric,
            row.criteria,
            row.code_key,
            row.dataset_ids,
        ) = target
        if not created:
            row.version = int(row.version or 1) + 1
        changed += 1

    if removed or changed:
        db.flush()
    return changed


def populate(
    db: Session,
    *,
    with_tickets: bool = True,
    with_conversations: bool = True,
) -> dict:
    """写入示例数据。评测隔离库用 with_tickets=False 保证每次运行从干净状态开始。"""
    def _staff(employee_no: str, email: str, name: str, role: str) -> User:
        """演示同事：库里有就认领，没有才新建。"""
        user = db.query(User).filter(User.employee_no == employee_no).first()
        if user is None:
            user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(
                email=email,
                employee_no=employee_no,
                password_hash=hash_password(PASSWORD),
                name=name,
                role=role,
                status="online",
                permissions=json.dumps(defaults_for(role), ensure_ascii=False),
            )
            db.add(user)
            db.flush()
        return user

    agent1 = _staff("1000002", "agent@showcase.local", "李婷", "agent")
    agent2 = _staff("1000003", "agent2@showcase.local", "王浩然", "agent")
    supervisor = _staff("1000001", "supervisor@showcase.local", "陈明远", "supervisor")

    products: list[Product] = []
    for index, (
        name,
        category,
        description,
        policy,
        window,
        fee,
        evidence,
        evidence_types,
        entry_method,
        needs_reservation,
    ) in enumerate(PRODUCT_SPECS):
        # 示例价格 · 非实测：仅用于预算档位与候选排序演示。
        meta = PRESALE_META[index] if index < len(PRESALE_META) else ("", None, [], [])
        product = Product(
            name=name,
            category=category,
            description=description,
            price=40.0 + index * 15,
            scenic_area_id=f"SA-{index + 1:03d}",
            customer_page_url=f"https://ttzm.example.com/products/{index + 1:03d}",
            entry_method=entry_method,
            needs_reservation=needs_reservation,
            city="深圳",
            area=meta[0],
            indoor=meta[1],
            suitable_for=meta[2],
            tags=meta[3],
        )
        db.add(product)
        db.flush()
        db.add(
            RefundRule(
                product_id=product.id,
                version="v2026-09",
                policy_text=policy,
                source="后台配置",
                refund_window_hours=window,
                fee_rate=fee,
                evidence_required=evidence,
                evidence_types=evidence_types,
                effective_from=RULE_EFFECTIVE_FROM,
                effective_to=RULE_EFFECTIVE_TO,
            )
        )
        # 示例改期规则与余位（示例数据，非真实库存）：出行前 24 小时可改一次。
        db.add(
            RescheduleRule(
                product_id=product.id,
                version="v2026-09",
                policy_text="出行前 24 小时可改期一次，收取 10% 手续费。",
                window_hours=24,
                fee_rate=0.1,
                source="后台配置",
                effective_from=RULE_EFFECTIVE_FROM,
                effective_to=RULE_EFFECTIVE_TO,
            )
        )
        today = datetime.now().date()
        for offset in range(1, 15):
            db.add(
                ProductAvailability(
                    product_id=product.id,
                    slot_date=(today + timedelta(days=offset)).isoformat(),
                    remaining=10,
                )
            )
        db.flush()
        products.append(product)

    # 多城售前演示产品（示例数据 · 非真实产品/价格/库存）。
    for index, spec in enumerate(CITY_PRODUCT_SPECS):
        (
            name,
            category,
            description,
            policy,
            window,
            fee,
            evidence,
            evidence_types,
            entry_method,
            needs_reservation,
            price,
            city,
            area,
            indoor,
            suitable_for,
            tags,
        ) = spec
        product = Product(
            name=name,
            category=category,
            description=description,
            price=price,
            scenic_area_id=f"SA-CITY-{index + 1:03d}",
            customer_page_url=f"https://ttzm.example.com/products/city-{index + 1:03d}",
            entry_method=entry_method,
            needs_reservation=needs_reservation,
            city=city,
            area=area,
            indoor=indoor,
            suitable_for=suitable_for,
            tags=tags,
        )
        db.add(product)
        db.flush()
        db.add(
            RefundRule(
                product_id=product.id,
                version="v2026-09",
                policy_text=policy,
                source="后台配置",
                refund_window_hours=window,
                fee_rate=fee,
                evidence_required=evidence,
                evidence_types=evidence_types,
                effective_from=RULE_EFFECTIVE_FROM,
                effective_to=RULE_EFFECTIVE_TO,
            )
        )
        db.add(
            RescheduleRule(
                product_id=product.id,
                version="v2026-09",
                policy_text="出行前 24 小时可改期一次，收取 10% 手续费。",
                window_hours=24,
                fee_rate=0.1,
                source="后台配置",
                effective_from=RULE_EFFECTIVE_FROM,
                effective_to=RULE_EFFECTIVE_TO,
            )
        )
        today = datetime.now().date()
        for offset in range(1, 15):
            db.add(
                ProductAvailability(
                    product_id=product.id,
                    slot_date=(today + timedelta(days=offset)).isoformat(),
                    remaining=10,
                )
            )
        db.flush()
        products.append(product)

    db.add_all(
        [
            PlatformRule(
                topic=topic,
                key=key,
                value=value,
                version="v2026-09",
                effective_from=RULE_EFFECTIVE_FROM,
                effective_to=RULE_EFFECTIVE_TO,
            )
            for topic, key, value in PLATFORM_RULE_SPECS
        ]
    )
    db.flush()

    order1 = Order(
        order_no="8821",
        product_id=products[0].id,
        customer_name="张女士",
        customer_phone="13800008821",
        travel_time=datetime(2026, 12, 7, 10, 0),
        paid_amount=128.0,
        ticket_count=2,
        status="待出行",
    )
    order2 = Order(
        order_no="8790",
        product_id=products[1].id,
        customer_name="李先生",
        customer_phone="13900008790",
        travel_time=datetime(2026, 12, 11, 10, 0),
        paid_amount=88.0,
        ticket_count=1,
        status="待出行",
    )
    order3 = Order(
        order_no="8764",
        product_id=products[2].id,
        customer_name="王女士",
        customer_phone="13700008764",
        travel_time=datetime(2026, 12, 7, 10, 0),
        paid_amount=256.0,
        ticket_count=2,
        status="待出行",
    )
    order4 = Order(
        order_no="8712",
        product_id=products[0].id,
        customer_name="陈先生",
        customer_phone="13600008712",
        travel_time=datetime(2026, 12, 7, 10, 0),
        paid_amount=38.0,
        ticket_count=1,
        status="待出行",
    )
    # 同一手机号名下多笔订单：演示「手机号多笔候选」与候选确认。
    order5 = Order(
        order_no="8831",
        product_id=products[3].id,
        customer_name="张女士",
        customer_phone="13800008821",
        travel_time=datetime(2026, 12, 7, 10, 0),
        paid_amount=158.0,
        ticket_count=1,
        status="待出行",
    )
    order6 = Order(
        order_no="8832",
        product_id=products[8].id,
        customer_name="张女士",
        customer_phone="13800008821",
        travel_time=datetime(2026, 12, 8, 10, 0),
        paid_amount=96.0,
        ticket_count=2,
        status="待出行",
    )
    # 常驻「已过期」订单：给「已过出行时间才来退」这类用例用。
    # 偏移是负数，showcase_data 每次刷新后它仍在过去，不需要另造数据。
    order7 = Order(
        order_no="8701",
        product_id=products[0].id,
        customer_name="赵女士",
        customer_phone="13800008701",
        travel_time=_travel(days=-3),
        paid_amount=76.0,
        ticket_count=2,
        status="已出行",
    )
    db.add_all([order1, order2, order3, order4, order5, order6, order7])
    db.flush()

    extra_orders: list[Order] = []
    for order_no, product_index, phone, days, paid in EXTRA_ORDER_SPECS:
        extra_orders.append(
            Order(
                order_no=order_no,
                product_id=products[product_index].id,
                customer_name="示例顾客",
                customer_phone=phone,
                travel_time=_travel(days=days),
                paid_amount=paid,
                ticket_count=1,
                status="待出行",
            )
        )
    db.add_all(extra_orders)
    db.flush()

    if with_tickets:

        def make_ticket(
            order: Order,
            reason: str,
            request: str,
            action: str,
            evidence_status: str,
            session_id: str,
        ) -> Ticket:
            rule = get_rule(db, order.product_id)
            quote = quote_refund(order, rule)
            normalized = f"退款：订单 {order.order_no}，原因 {reason}"
            summary, facts, handoff = build_ticket_content(
                order, quote, reason, request, normalized, evidence_status
            )
            ticket = create_ticket(
                db,
                order,
                rule,
                quote,
                request,
                normalized,
                reason,
                session_id=session_id,
                summary=summary,
                key_facts=facts,
                evidence_status=evidence_status,
                status="new",
                handoff_summary=handoff,
            )
            if action == "escalate":
                transition_ticket(db, ticket, "open", agent1)
                transition_ticket(db, ticket, "escalate", agent1, note="例外/争议，转主管")
            elif action == "open":
                transition_ticket(db, ticket, "open", agent1)
            elif action == "request_evidence":
                transition_ticket(db, ticket, "open", agent1)
                transition_ticket(db, ticket, "request_evidence", agent1)
            elif action == "approve":
                transition_ticket(db, ticket, "open", agent1)
                transition_ticket(db, ticket, "approve", supervisor, note="核对通过", rule_confirmed=True)
            return ticket

        tickets = {
            # 订单 8821 已提交一条退款工单（处理中）：演示「退款到哪一步了」。
            "S-showcase-1040": make_ticket(
                order1,
                "change_of_plan",
                "明天去不了了，能退吗",
                "open",
                "none",
                "S-showcase-1040",
            ),
            "S-showcase-1041": make_ticket(
                order2,
                "change_of_plan",
                "临时有事去不了，博物馆的票能退吗",
                "escalate",
                "none",
                "S-showcase-1041",
            ),
            "S-showcase-1042": make_ticket(
                order3,
                "illness",
                "孩子发烧了，明天真去不了，能全退吗",
                "request_evidence",
                "requested",
                "S-showcase-1042",
            ),
            "S-showcase-1039": make_ticket(
                order4,
                "other",
                "这个票我不想去了，帮我退了吧",
                "approve",
                "none",
                "S-showcase-1039",
            ),
        }

        if with_conversations:
            now = datetime.utcnow()
            session_specs = (
                ("S-showcase-1040", agent1, "human", "C-1001", 3, "wecom"),
                ("S-showcase-1041", agent1, "waiting_human", "C-1002", 6, "feishu"),
                ("S-showcase-1042", agent2, "waiting_human", "C-1003", 9, "wecom"),
                ("S-showcase-1039", agent1, "ai", "C-1004", 12, "web"),
            )
            for session_id, owner, mode, conversation_no, minutes_ago, channel in session_specs:
                ticket = tickets[session_id]
                messages = SHOWCASE_CONVERSATIONS[session_id]
                last_message_at = now - timedelta(minutes=minutes_ago)
                started_at = last_message_at - timedelta(
                    seconds=sum(gap for _, _, gap in messages)
                )
                session = ChatSession(
                    session_id=session_id,
                    state={"mode": "done"},
                    owner_id=owner.id,
                    conversation_no=conversation_no,
                    channel=channel,
                    handling_mode=mode,
                    intent=ticket.intent,
                    request_summary=ticket.customer_request[:200],
                    assigned_at=started_at - timedelta(minutes=6),
                    last_message_at=last_message_at,
                    waiting_since=(
                        last_message_at if mode == "waiting_human" else None
                    ),
                    unread_for_agent=1 if mode == "waiting_human" else 0,
                    created_at=started_at - timedelta(minutes=8),
                )
                session.progress_summary = progress_summary_for(session, ticket)
                db.add(session)
                sync_ticket_assignee(db, session)

                message_at = started_at
                for role, content, gap in messages:
                    message_at += timedelta(seconds=gap)
                    db.add(
                        ConversationMessage(
                            session_id=session_id,
                            role=role,
                            content=content,
                            created_at=message_at,
                        )
                    )

    eval_datasets, eval_examples = _seed_eval_data(db)
    eval_evaluators = _seed_evaluators(db)
    knowledge_docs = seed_knowledge(db)

    return {
        "users": 3,
        "products": len(products),
        "platform_rules": len(PLATFORM_RULE_SPECS),
        "orders": 6 + len(extra_orders),
        "tickets": 4 if with_tickets else 0,
        "sessions": 4 if with_tickets and with_conversations else 0,
        "eval_datasets": eval_datasets,
        "eval_examples": eval_examples,
        "eval_evaluators": eval_evaluators,
        "knowledge_docs": knowledge_docs,
    }


OWNER_EMAIL = "developer@showcase.local"
OWNER_NAME = "开发者"


def ensure_showcase_accounts() -> None:
    """保证 5 个演示账号都在：工号登录，密码统一。

    老库里的账号按邮箱认领，补上工号、改成新的演示姓名，并重置一次密码；
    已经有工号的账号之后不再覆盖密码，避免把改过的密码冲掉。
    """
    db = SessionLocal()
    try:
        # 旧库用 ALTER TABLE 加的列，历史行可能是 NULL。
        db.query(User).filter(User.enabled.is_(None)).update(
            {User.enabled: True}, synchronize_session=False
        )
        db.query(User).filter(User.token_version.is_(None)).update(
            {User.token_version: 0}, synchronize_session=False
        )
        db.commit()

        # 角色权限页改过之后，以库里的角色配置为准，别再回填代码默认值。
        role_store: dict = {}
        raw_roles = get_setting(db, "role_permissions")
        if raw_roles:
            try:
                role_store = json.loads(raw_roles) or {}
            except ValueError:
                role_store = {}

        def showcase_defaults(role: str) -> dict[str, str]:
            if role in role_store:
                return clean_permissions(role_store[role], role)
            return defaults_for(role)

        created: list[str] = []
        for spec in SHOWCASE_ACCOUNTS:
            user = db.query(User).filter(User.employee_no == spec["employee_no"]).first()
            if user is None:
                user = db.query(User).filter(User.email == spec["email"]).first()
            first_time = user is None or not user.employee_no
            if user is None:
                user = User(
                    email=spec["email"],
                    employee_no=spec["employee_no"],
                    phone=spec.get("phone"),
                    password_hash=hash_password(SHOWCASE_PASSWORD),
                    name=spec["name"],
                    role=spec["role"],
                    status="online",
                    enabled=True,
                    hired_at=datetime.fromisoformat(spec["hired_at"]) if spec.get("hired_at") else None,
                    token_version=0,
                    permissions=json.dumps(showcase_defaults(spec["role"]), ensure_ascii=False),
                )
                db.add(user)
                created.append(f"{spec['employee_no']} {spec['name']}")
                continue
            user.employee_no = spec["employee_no"]
            user.phone = spec.get("phone") or user.phone
            user.name = spec["name"]
            user.role = spec["role"]
            user.enabled = True
            # 老库补入职日期：只在为空时写，之后手工改过的不覆盖。
            if user.hired_at is None and spec.get("hired_at"):
                user.hired_at = datetime.fromisoformat(spec["hired_at"])
            if not user.permissions:
                # 老库第一次补权限：按当前角色给一套默认值，之后改过就不再覆盖。
                user.permissions = json.dumps(showcase_defaults(spec["role"]), ensure_ascii=False)
            else:
                # 新功能上线：老账号的权限 JSON 里缺「知识库 / 知识库管理 / 开发者后台」时按角色默认补上。
                try:
                    current = json.loads(user.permissions) or {}
                except ValueError:
                    current = {}
                defaults = showcase_defaults(spec["role"])
                changed = False
                for feature_key in (
                    "knowledge",
                    "knowledge_admin",
                    "observe",
                    "diagnosis",
                    "developer_tools",
                    "integrations",
                ):
                    default_level = defaults.get(feature_key)
                    if default_level and feature_key not in current:
                        current[feature_key] = default_level
                        changed = True
                if changed:
                    user.permissions = json.dumps(current, ensure_ascii=False)
            if first_time:
                user.password_hash = hash_password(SHOWCASE_PASSWORD)
                user.token_version = int(user.token_version or 0) + 1
        db.commit()
        if created:
            print("已创建演示账号：" + "，".join(created))
    finally:
        db.close()


def ensure_integrations_permission() -> None:
    """「外部接口」上线后，老库的角色矩阵和账号里没有这个键。

    只在缺键时补：主管只读、开发者可改；已经有这个键的一律不动，
    免得把权限页上手工调过的档位覆盖回去。每次启动跑一遍，幂等。
    """
    db = SessionLocal()
    try:
        raw = get_setting(db, "role_permissions")
        if raw:
            try:
                store = json.loads(raw) or {}
            except ValueError:
                store = {}
            changed = False
            if isinstance(store, dict):
                for role, level in (("supervisor", "view"), ("developer", "edit")):
                    bucket = store.get(role)
                    if isinstance(bucket, dict) and "integrations" not in bucket:
                        bucket["integrations"] = level
                        changed = True
            if changed:
                set_setting(db, "role_permissions", json.dumps(store, ensure_ascii=False))

        users = db.query(User).filter(User.role.in_(("supervisor", "developer"))).all()
        changed = False
        for user in users:
            try:
                permissions = json.loads(user.permissions or "{}")
            except (TypeError, ValueError):
                permissions = {}
            if not isinstance(permissions, dict) or "integrations" in permissions:
                continue
            permissions["integrations"] = "edit" if user.role == "developer" else "view"
            user.permissions = json.dumps(permissions, ensure_ascii=False)
            changed = True
        if changed:
            db.commit()
    finally:
        db.close()


def ensure_staff_signal_permission() -> None:
    """老库里的主管/开发者没有 signals 键：补成可编辑，避免页面只有开发者能进。"""
    db = SessionLocal()
    try:
        users = (
            db.query(User)
            .filter(User.role.in_(("supervisor", "developer")))
            .all()
        )
        changed = False
        for user in users:
            try:
                permissions = json.loads(user.permissions or "{}")
            except (TypeError, ValueError):
                permissions = {}
            if not isinstance(permissions, dict):
                permissions = {}
            if permissions.get("signals") != "edit":
                permissions["signals"] = "edit"
                user.permissions = json.dumps(permissions, ensure_ascii=False)
                changed = True
        if changed:
            db.commit()
    finally:
        db.close()


def seed_if_empty(force: bool = False) -> None:
    ensure_schema()
    preserved_settings: list[tuple[str, str]] = []
    if force:
        # 重建演示数据时保留模型设置等系统配置，避免把 API Key 一起清掉。
        old = SessionLocal()
        try:
            preserved_settings = [
                (row.key, row.value or "") for row in old.query(AppSetting).all()
            ]
        finally:
            old.close()
        Base.metadata.drop_all(bind=engine)
        ensure_schema()
    ensure_showcase_accounts()
    db = SessionLocal()
    try:
        if db.query(User).count() and not force:
            # 演示数据已在的老库可能还没有评测数据集与内置评估器，这里单独补一次。
            _seed_eval_data(db)
            _seed_evaluators(db)
            ensure_default_signal_rules(db)
            seed_knowledge(db)
            db.commit()
            # 评审队列：给还没评估过的存量会话补算一次信号（幂等，只处理 signal_keys 为空的）。
            backfill_signals(db, force=False)
            # 会话历史的示例会话（覆盖 13 个问题标签），缺哪条补哪条。
            seed_problem_examples(db)
            db.commit()
            ensure_staff_signal_permission()
            return
        counts = populate(db)
        for key, value in preserved_settings:
            db.merge(AppSetting(key=key, value=value))
        ensure_default_signal_rules(db)
        db.commit()
        backfill_signals(db, force=False)
        seed_problem_examples(db)
        db.commit()
        ensure_staff_signal_permission()
        print(
            "Seeded "
            + " ".join(f"{key}={value}" for key, value in counts.items())
        )
    finally:
        db.close()


def create_eval_engine():
    """为一次评测运行创建独立的内存数据库并灌入干净示例数据（不含工单）。"""
    eval_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eval_engine)
    Session = sessionmaker(bind=eval_engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        populate(db, with_tickets=False, with_conversations=False)
        db.commit()
    finally:
        db.close()
    return eval_engine


SHOWCASE_SESSION_CHANNELS = {
    "S-showcase-1040": "wecom",
    "S-showcase-1041": "feishu",
    "S-showcase-1042": "wecom",
    "S-showcase-1039": "web",
}


def ensure_showcase_session_channels() -> None:
    """给老库里的四条演示会话补入口渠道。

    只动 S-showcase-* 这四条演示数据，真实会话一律不碰；已经有非默认值的也不改。
    每次启动跑一遍，幂等。
    """
    db = SessionLocal()
    try:
        changed = False
        for session_id, channel in SHOWCASE_SESSION_CHANNELS.items():
            session = db.get(ChatSession, session_id)
            if session is None or session.channel not in (None, "", "web"):
                continue
            if session.channel == channel:
                continue
            session.channel = channel
            changed = True
        if changed:
            db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed_if_empty(force="--force" in sys.argv)
