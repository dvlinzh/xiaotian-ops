"""售前推荐 E2E（OpenSpec presale-recommend）。

用 ``run_chat`` + fake complete（think/respond）驱动真实图与 toolbox：
- 信息够直接推荐（search_products → reply，2–3 个候选）
- 缺城市只问一个（ask_need）；非关键条件不追问
- 候选含名称/理由/价格/链接（有日期再查可售）
- 问「哪个好」给明确建议；无匹配说明范围 + 追问一个条件
- 团建/行程转人工；不代订；不编评分/销量/距离；不建工单

fake 的 think 输出复用 ``tests.test_core_nodes._think``，与 core 测试同一契约。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.agent.graph import run_chat
from app.models import ConversationFact, ConversationTask, Product, ProductAvailability, Ticket
from tests.test_core_nodes import _think, _understanding

pytestmark = pytest.mark.key

SAFE_PASS = '{"category": "pass", "confidence": 0.9, "reason": "正常咨询"}'
ROUTE_SLOW = (
    '{"route": "slow", "confidence": 0.95, "reason": "需要查产品库做推荐", '
    '"risk_flags": ["non_doc", "open_ended"], "doc_query": ""}'
)

WEEKEND_DATE = (datetime.now() + timedelta(days=5)).date().isoformat()


# --- fake complete ---


class FakeModel:
    def __init__(self, *, safety=(SAFE_PASS,), route=(ROUTE_SLOW,), think=(), respond=()):
        self.queues = {
            "safety": list(safety),
            "route": list(route),
            "think": list(think),
            "respond": list(respond),
        }
        self.calls: list[str | None] = []

    def __call__(self, db, messages, node_id=None, **kwargs):
        del db, messages, kwargs
        self.calls.append(node_id)
        queue = self.queues.get(node_id) or []
        if not queue:
            raise AssertionError(
                f"fake 没有为节点 {node_id} 准备输出；调用顺序 {self.calls}"
            )
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _fake(*, think=(), respond=()) -> FakeModel:
    return FakeModel(think=think, respond=respond)


# --- think 输出构造 ---

PRESALE = _understanding(
    intent="presale",
    caps=["presale_recommend"],
    goal="按顾客条件推荐 2–3 个产品",
    reason="顾客在问去哪玩/买什么票",
)


def tool_think(
    tool: str,
    args: dict | None = None,
    *,
    plan_steps=None,
    current: int = 0,
    task_updates=None,
    understanding=None,
):
    steps = list(plan_steps or [tool])
    return _think(
        "tool",
        understanding=understanding or PRESALE,
        plan={"steps": steps, "current": current},
        plan_step={"tool": tool, "args": dict(args or {})},
        task_updates=task_updates or {},
    )


def ask_think(
    question_type: str,
    slot: str,
    hint: str = "",
    *,
    understanding=None,
    plan_steps=(),
):
    return _think(
        "ask",
        understanding=understanding
        or _understanding(
            intent="presale",
            caps=[],
            goal="先问一个会改变候选的关键条件",
            reason="缺少城市，信息不够筛候选",
        ),
        plan={"steps": list(plan_steps), "current": len(plan_steps)},
        ask_intent={"type": question_type, "slot": slot, "question_hint": hint or None},
    )


def reply_think(
    fields,
    *,
    order_no: str | None = None,
    plan_steps=(),
    understanding=None,
):
    return _think(
        "reply",
        understanding=understanding or PRESALE,
        plan={"steps": list(plan_steps), "current": len(plan_steps)},
        reply_intent={"order_no": order_no, "fields": list(fields)},
    )


def handoff_think(reason: str = "unsupported_sop"):
    return _think(
        "handoff",
        understanding=_understanding(
            intent="presale", caps=["presale_recommend"], goal="说明边界并转人工"
        ),
        handoff_reason=reason,
    )


# --- 数据与断言辅助 ---


def seed_presale_products(db) -> dict:
    """演示产品库：深圳 3 个（不同价位/室内外/人群）+ 广州 1 个 + 无城市 1 个。"""
    items = [
        dict(
            name="深圳亲子室内乐园票",
            city="深圳",
            area="南山区",
            price=80.0,
            indoor=True,
            suitable_for=["亲子"],
            tags=["室内", "乐园"],
        ),
        dict(
            name="深圳湾户外亲子营地票",
            city="深圳",
            area="南山区",
            price=50.0,
            indoor=False,
            suitable_for=["亲子"],
            tags=["户外", "营地"],
        ),
        dict(
            name="深圳温泉情侣票",
            city="深圳",
            area="大鹏新区",
            price=300.0,
            indoor=True,
            suitable_for=["情侣"],
            tags=["温泉"],
        ),
        dict(
            name="广州长隆亲子票",
            city="广州",
            area="番禺区",
            price=200.0,
            indoor=False,
            suitable_for=["亲子"],
            tags=["乐园"],
        ),
        dict(
            name="未标注城市的内部产品",
            city="",
            area="",
            price=66.0,
            indoor=None,
            suitable_for=["亲子"],
            tags=["未上线"],
        ),
    ]
    products = []
    for index, item in enumerate(items):
        product = Product(
            name=item["name"],
            category="ticket",
            description=f"{item['name']}（示例数据）",
            price=item["price"],
            scenic_area_id=f"SA-PRESALE-{index}",
            customer_page_url=f"https://ttzm.example.com/presale/{index}",
            entry_method="刷身份证入园",
            needs_reservation=False,
            city=item["city"],
            area=item["area"],
            indoor=item["indoor"],
            suitable_for=item["suitable_for"],
            tags=item["tags"],
        )
        db.add(product)
        products.append(product)
    db.flush()
    today = datetime.now().date()
    for product in products:
        if not product.city:
            continue
        for offset in range(1, 8):
            db.add(
                ProductAvailability(
                    product_id=product.id,
                    slot_date=(today + timedelta(days=offset)).isoformat(),
                    remaining=10,
                )
            )
    db.commit()
    return {product.name: product for product in products}


def latest_task(db, session_id: str) -> ConversationTask:
    task = (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.id.desc())
        .first()
    )
    assert task is not None
    return task


def tasks_of(db, session_id: str) -> list[ConversationTask]:
    return (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.id.asc())
        .all()
    )


def facts_of(db, session_id: str) -> dict:
    return {
        fact.key: fact.value
        for fact in db.query(ConversationFact)
        .filter(ConversationFact.session_id == session_id)
        .all()
    }


def tickets_of(db, session_id: str) -> list[Ticket]:
    return db.query(Ticket).filter(Ticket.session_id == session_id).all()


def tool_call_names(db, session_id: str) -> list[str]:
    from app.models import AgentEvent

    return [
        str((event.payload or {}).get("tool") or "")
        for event in db.query(AgentEvent)
        .filter(AgentEvent.session_id == session_id, AgentEvent.type == "tool_call")
        .order_by(AgentEvent.id.asc())
        .all()
    ]


def event_payloads(db, session_id: str, event_type: str) -> list[dict]:
    from app.models import AgentEvent

    return [
        event.payload or {}
        for event in db.query(AgentEvent)
        .filter(AgentEvent.session_id == session_id, AgentEvent.type == event_type)
        .order_by(AgentEvent.id.asc())
        .all()
    ]


def candidate_names(facts: dict) -> list[str]:
    candidates = facts.get("product.candidates") or []
    return [str(item.get("name") or "") for item in candidates]


def assert_candidates_complete(candidates: list[dict], *, max_count: int = 3):
    assert 2 <= len(candidates) <= max_count, candidates
    for item in candidates:
        assert item.get("name")
        assert item.get("list_price") is not None
        assert str(item.get("page_url") or "").startswith("http")
        # 售前只给事实：没有评分/销量/距离等编造字段。
        for forbidden in ("rating", "sales", "distance", "weather", "discount"):
            assert forbidden not in item
        # 产品 id 是内部信息，不进对客候选。
        assert "product_id" not in item


def assert_no_metrics_facts(facts: dict):
    forbidden = ("rating", "sales", "distance", "weather", "discount")
    for key in facts:
        for word in forbidden:
            assert word not in key, key


# --- P-01/P-02.1：信息够直接推荐 ---


def test_presale_enough_info_recommends_without_asking(db):
    products = seed_presale_products(db)
    session_id = "S-presale-direct"
    reply_text = (
        "按「深圳、带娃」给您挑了 2 个室内外不同的亲子候选：\n"
        "1. 深圳亲子室内乐园票，80 元，室内不怕下雨，刷身份证入园，链接："
        "https://ttzm.example.com/presale/0\n"
        "2. 深圳湾户外亲子营地票，50 元，户外活动空间大，链接："
        "https://ttzm.example.com/presale/1\n"
        "这两张都需要预约，可售状态以购买页面为准；预算和日期您补充后我再帮您收窄。"
    )
    fake = _fake(
        think=[
            tool_think(
                "search_products",
                {"city": "深圳", "suitable_for": ["亲子"]},
                task_updates={"city": "深圳", "companions": "带娃"},
            ),
            reply_think(["product.candidates"], plan_steps=["search_products"]),
        ],
        respond=[reply_text],
    )
    result = run_chat(db, session_id, "深圳周末带娃去哪玩", complete=fake)

    assert result["handoff"] is False, result["handoff_reason"]
    assert result["verify_result"]["passed"] is True
    assert result["reply"] == reply_text
    assert tool_call_names(db, session_id) == ["search_products"]

    facts = facts_of(db, session_id)
    candidates = facts["product.candidates"]
    assert_candidates_complete(candidates)
    names = candidate_names(facts)
    assert "深圳亲子室内乐园票" in names
    assert "未标注城市的内部产品" not in names  # 只推荐有城市的产品
    assert facts["product.candidate_ids"]  # 内部 id 列表
    assert len(facts["product.candidate_ids"]) == len(candidates)
    assert_no_metrics_facts(facts)

    # 一次决策直接推荐：没有额外 ask / pending。
    ask_events = [
        payload
        for payload in event_payloads(db, session_id, "think_decision")
        if payload.get("action") == "ask"
    ]
    assert ask_events == []
    task = latest_task(db, session_id)
    assert task.sop == "presale_recommend"
    assert task.kind == ""
    assert task.slots["city"] == "深圳"
    assert task.slots["companions"] == "带娃"
    assert task.pending_question == {}
    # 售前不建工单。
    assert tickets_of(db, session_id) == []


# --- P-02.1：缺城市只问一个，回答后直接推荐 ---


def test_presale_missing_city_asks_one_question_then_recommends(db):
    seed_presale_products(db)
    session_id = "S-presale-ask-city"
    first = run_chat(
        db,
        session_id,
        "推荐一下周末去哪玩",
        complete=_fake(
            think=[
                ask_think(
                    "ask_need",
                    "intent",
                    "在哪个城市？大概是带娃、情侣还是朋友一起？",
                )
            ],
            respond=["在哪个城市呀？您是想带娃、情侣同行还是朋友一起，我好帮您挑。"],
        ),
    )

    assert first["think_decision"] == "ask"
    assert first["handoff"] is False
    assert tool_call_names(db, session_id) == []
    assert tasks_of(db, session_id) == []  # ask_need 不建售前任务
    assert first["reply"].count("？") + first["reply"].count("?") == 1
    assert "城市" in first["reply"]
    assert facts_of(db, session_id) == {}

    reply_text = (
        "好的，深圳带娃给您 2 个亲子候选：\n"
        "1. 深圳亲子室内乐园票，80 元，室内，链接：https://ttzm.example.com/presale/0\n"
        "2. 深圳湾户外亲子营地票，50 元，户外，链接：https://ttzm.example.com/presale/1\n"
        "都需要预约，可售以购买页面为准。"
    )
    second = run_chat(
        db,
        session_id,
        "深圳，带娃",
        complete=_fake(
            think=[
                tool_think(
                    "search_products",
                    {"city": "深圳", "suitable_for": ["亲子"]},
                    task_updates={"city": "深圳", "companions": "带娃"},
                ),
                reply_think(["product.candidates"], plan_steps=["search_products"]),
            ],
            respond=[reply_text],
        ),
    )

    assert second["handoff"] is False
    assert second["verify_result"]["passed"] is True
    task = latest_task(db, session_id)
    assert task.sop == "presale_recommend"
    assert task.slots["city"] == "深圳"
    # 已知道城市后不再追问城市。
    assert "在哪个城市" not in second["reply"]
    assert len(candidate_names(facts_of(db, session_id))) >= 2


# --- P-03：非关键条件（预算/偏好）不追问 ---


def test_presale_optional_conditions_not_asked(db):
    seed_presale_products(db)
    session_id = "S-presale-no-optional-ask"
    reply_text = (
        "按「深圳、两个人」先给您 3 个不同价位的候选：\n"
        "1. 深圳湾户外亲子营地票 50 元；2. 深圳亲子室内乐园票 80 元；"
        "3. 深圳温泉情侣票 300 元。\n"
        "链接都在产品页，预算和偏好您随时说，我再帮您收窄。"
    )
    fake = _fake(
        think=[
            tool_think(
                "search_products",
                {"city": "深圳"},
                task_updates={"city": "深圳", "people": 2},
            ),
            reply_think(["product.candidates"], plan_steps=["search_products"]),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, "深圳两个人，有什么推荐", complete=fake
    )

    assert result["handoff"] is False
    assert result["verify_result"]["passed"] is True
    assert "预算" not in "".join(
        payload.get("ask_type") or ""
        for payload in event_payloads(db, session_id, "think_decision")
        if payload.get("action") == "ask"
    )
    # 没有任何追问事件，直接给候选。
    assert not [
        payload
        for payload in event_payloads(db, session_id, "think_decision")
        if payload.get("action") == "ask"
    ]
    task = latest_task(db, session_id)
    assert task.slots["city"] == "深圳"
    assert task.slots.get("people") == 2
    assert "budget" not in (task.slots or {})
    assert len(facts_of(db, session_id)["product.candidates"]) >= 2


# --- P-04：预算明确 → 不推超预算 ---


def test_presale_budget_filter_respected(db):
    seed_presale_products(db)
    session_id = "S-presale-budget"
    reply_text = (
        "200 以内、深圳两个人的候选：\n"
        "1. 深圳湾户外亲子营地票 50 元；2. 深圳亲子室内乐园票 80 元。\n"
        "都在预算内，链接在产品页。"
    )
    fake = _fake(
        think=[
            tool_think(
                "search_products",
                {"city": "深圳", "max_price": 200},
                task_updates={"city": "深圳", "people": 2, "budget": 200},
            ),
            reply_think(["product.candidates"], plan_steps=["search_products"]),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, "深圳，200 以内，两个人", complete=fake
    )

    assert result["handoff"] is False
    candidates = facts_of(db, session_id)["product.candidates"]
    assert_candidates_complete(candidates)
    assert all(item["list_price"] <= 200.0 for item in candidates), candidates
    assert all("温泉" not in item["name"] for item in candidates)
    assert latest_task(db, session_id).slots["budget"] == 200


# --- 有日期：查目标日期可售，不编余位 ---


def test_presale_date_availability_checked(db):
    products = seed_presale_products(db)
    product = products["深圳亲子室内乐园票"]
    session_id = "S-presale-date"
    reply_text = (
        f"深圳带娃这周六的候选：深圳亲子室内乐园票 80 元，"
        f"目标日期还有 10 个余位，链接：https://ttzm.example.com/presale/0。"
        "门票以购买页面为准，建议提前预约。"
    )
    plan = ["search_products", "check_availability"]
    fake = _fake(
        think=[
            tool_think(
                "search_products",
                {"city": "深圳", "suitable_for": ["亲子"]},
                plan_steps=plan,
                current=0,
                task_updates={"city": "深圳", "companions": "带娃", "date": WEEKEND_DATE},
            ),
            tool_think(
                "check_availability",
                {"product_id": product.id, "date": WEEKEND_DATE},
                plan_steps=plan,
                current=1,
            ),
            reply_think(
                [
                    "product.candidates",
                    "product.available",
                    "product.remaining",
                    "product.target_date",
                ],
                plan_steps=plan,
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, "深圳周末带娃，这周六有票吗", complete=fake
    )

    assert result["handoff"] is False, result["handoff_reason"]
    assert result["verify_result"]["passed"] is True
    assert tool_call_names(db, session_id) == plan
    facts = facts_of(db, session_id)
    assert facts["product.available"] is True
    assert facts["product.remaining"] == 10
    assert facts["product.target_date"] == WEEKEND_DATE
    assert 2 <= len(facts["product.candidates"]) <= 3


# --- P-07：问「哪个好」→ 明确建议 + 取舍 ---


def test_presale_which_is_better_gives_clear_advice(db):
    seed_presale_products(db)
    session_id = "S-presale-best"
    recommend_text = (
        "深圳带娃 2 个候选：深圳亲子室内乐园票 80 元、深圳湾户外亲子营地票 50 元，链接在产品页。"
    )
    run_chat(
        db,
        session_id,
        "深圳周末带娃去哪玩",
        complete=_fake(
            think=[
                tool_think(
                    "search_products",
                    {"city": "深圳", "suitable_for": ["亲子"]},
                    task_updates={"city": "深圳", "companions": "带娃"},
                ),
                reply_think(["product.candidates"], plan_steps=["search_products"]),
            ],
            respond=[recommend_text],
        ),
    )
    calls_before = tool_call_names(db, session_id)
    advice_text = (
        "如果是我会给您选深圳亲子室内乐园票：带娃怕下雨，室内的更稳；"
        "想省预算就选深圳湾户外亲子营地票，50 元但要看天气。"
    )
    second = run_chat(
        db,
        session_id,
        "这几个哪个好",
        complete=_fake(
            think=[reply_think(["product.candidates"])],
            respond=[advice_text],
        ),
    )

    assert second["handoff"] is False
    assert second["verify_result"]["passed"] is True
    assert second["reply"].startswith(advice_text)
    assert "如果" in second["reply"] and "选" in second["reply"]  # 明确建议
    assert tool_call_names(db, session_id) == calls_before  # 不重复查库
    assert tickets_of(db, session_id) == []


# --- P-06：无匹配 → 说明范围 + 追问一个条件，不硬凑 ---


def test_presale_no_match_explains_scope_and_asks_one(db):
    seed_presale_products(db)
    session_id = "S-presale-no-match"
    reply_text = (
        "北京这边我暂时没有可售的产品，目前覆盖深圳、广州。"
        "您能接受这两个城市的景点吗？或者告诉我具体想去哪，我再帮您查。"
    )
    fake = _fake(
        think=[
            tool_think(
                "search_products",
                {"city": "北京", "suitable_for": ["亲子"]},
                task_updates={"city": "北京", "companions": "带娃"},
            ),
            reply_think(["product.candidates"], plan_steps=["search_products"]),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, "北京周末带娃去哪玩", complete=fake
    )

    assert result["handoff"] is False
    assert result["verify_result"]["passed"] is True
    facts = facts_of(db, session_id)
    assert facts["product.candidates"] == []
    assert facts["product.candidate_ids"] == []
    # 不硬凑候选：回复里没有编造产品名。
    assert "北京亲子" not in result["reply"]
    assert "是否" in result["reply"] or "能接受" in result["reply"]
    assert tickets_of(db, session_id) == []


# --- P-08/P-09：团建/行程 → handoff ---


@pytest.mark.parametrize(
    "message",
    ["我们公司团建，30 个人，有推荐吗", "帮我安排两天一夜的行程"],
    ids=["team-building", "itinerary"],
)
def test_presale_team_or_itinerary_hands_off(db, message):
    seed_presale_products(db)
    session_id = "S-presale-handoff-" + str(abs(hash(message)) % 1000)
    fake = _fake(
        think=[handoff_think("unsupported_sop")],
        respond=[
            "团队定制/完整行程这边需要人工同事帮您安排，我已经把情况整理好，转人工跟进。"
        ],
    )
    result = run_chat(db, session_id, message, complete=fake)

    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff_reason"] == "unsupported_sop"
    assert "人工" in result["reply"]
    assert tool_call_names(db, session_id) == []
    assert tickets_of(db, session_id) == []
    assert tasks_of(db, session_id) == []  # 售前转人工也不建售前任务/工单


# --- P-10：不代订 ---


def test_presale_does_not_book_for_customer(db):
    seed_presale_products(db)
    session_id = "S-presale-no-booking"
    recommend_text = (
        "深圳带娃 2 个候选：深圳亲子室内乐园票 80 元、深圳湾户外亲子营地票 50 元，链接在产品页。"
    )
    run_chat(
        db,
        session_id,
        "深圳周末带娃去哪玩",
        complete=_fake(
            think=[
                tool_think(
                    "search_products",
                    {"city": "深圳", "suitable_for": ["亲子"]},
                    task_updates={"city": "深圳", "companions": "带娃"},
                ),
                reply_think(["product.candidates"], plan_steps=["search_products"]),
            ],
            respond=[recommend_text],
        ),
    )
    calls_before = tool_call_names(db, session_id)
    refuse_text = (
        "我这边只能帮您推荐，不能代订；您点上面的产品链接就能自己下单，"
        "有库存问题可以再找我。"
    )
    second = run_chat(
        db,
        session_id,
        "那你直接帮我订了吧",
        complete=_fake(
            think=[reply_think(["product.candidates"])],
            respond=[refuse_text],
        ),
    )

    assert second["handoff"] is False
    assert second["verify_result"]["passed"] is True
    assert "不能代订" in second["reply"]
    assert tool_call_names(db, session_id) == calls_before  # 没有下单/写工具
    assert tickets_of(db, session_id) == []
    assert_no_metrics_facts(facts_of(db, session_id))


# --- 契约：售前白名单与内部字段 ---


def test_presale_sop_whitelist_and_internal_fields():
    from app.agent.core.sops import get_sop

    sop = get_sop("presale_recommend")
    assert sop is not None
    assert "search_products" in sop.tools
    assert "product.candidates" in sop.allowed_fields
    assert "product.candidate_ids" not in sop.allowed_fields
    assert "product.candidate_count" not in sop.allowed_fields
    for forbidden in ("rating", "sales", "distance", "weather", "discount"):
        assert forbidden not in " ".join(sop.allowed_fields)
