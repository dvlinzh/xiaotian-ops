"""会话历史的示例会话：把 13 个问题标签各覆盖一遍。

这些是演示数据（和 C-1001~C-1008 一样由 seed 灌入），不是线上真实会话。
只在库里还没有这些 conversation_no 时插入，重复启动不会翻倍。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .models import AgentTrace, ChatSession, ConversationMessage, User

DEFAULT_NODES = [
    {"name": "理解", "ms": 380},
    {"name": "检索", "ms": 720},
    {"name": "生成", "ms": 1480},
]

SAMPLE_SESSIONS: list[dict] = [
    {
        "no": "C-2001",
        "intent": "退款咨询",
        "summary": "跨城演出票退票手续费怎么算",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 18,
        "messages": [
            ("user", "跨城的演出票，退的话手续费怎么算", 0),
            ("bot", "不同项目规则不太一样，一般按开演前时间分档，具体以订单页展示为准～", 9),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.42,
                "reply": "不同项目规则不太一样，一般按开演前时间分档，具体以订单页展示为准～",
                "tokens": 1620,
            }
        ],
    },
    {
        "no": "C-2002",
        "intent": "退款咨询",
        "summary": "订单 8821 的动物园票能退多少",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 55,
        "messages": [
            ("user", "订单8821，动物园的票，现在还能退多少", 0),
            ("bot", "按规则可退 ¥198，确认后我帮您提交。", 12),
            ("user", "页面上写的128啊，怎么不一样", 48),
            ("bot", "抱歉，我重新核对了，实际可退 ¥128，以订单页为准。", 61),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.72,
                "reply": "按规则可退 ¥198，确认后我帮您提交。",
                "tokens": 1980,
                "tools": [
                    (
                        "quote_refund",
                        {"order_no": "8821"},
                        {"summary": "可退 ¥128"},
                    )
                ],
                "verify": {"passed": False, "problems": ["退款金额与规则不一致"]},
            },
            {
                "reply_index": 3,
                "confidence": 0.86,
                "reply": "抱歉，我重新核对了，实际可退 ¥128，以订单页为准。",
                "tokens": 1740,
            },
        ],
    },
    {
        "no": "C-2003",
        "intent": "场馆咨询",
        "summary": "海洋馆有没有轮椅通道",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 96,
        "messages": [
            ("user", "欢乐海岸那个海洋馆，有轮椅通道吗", 0),
            ("bot", "这边没有查到无障碍设施的明确说明，建议到场后问一下现场工作人员。", 14),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.68,
                "reply": "这边没有查到无障碍设施的明确说明，建议到场后问一下现场工作人员。",
                "tokens": 1560,
                "tools": [
                    (
                        "search_knowledge",
                        {"query": "欢乐海岸 海洋馆 无障碍 轮椅"},
                        {"summary": ""},
                    )
                ],
            }
        ],
    },
    {
        "no": "C-2004",
        "intent": "改期咨询",
        "summary": "周六的票能不能改到周日",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 140,
        "messages": [
            ("user", "买了周六的票，能改到周日不", 0),
            ("bot", "改期要看项目规则，一般开演前 24 小时可以申请一次。", 11),
            ("user", "那到底能不能改啊", 55),
            ("bot", "改期要看项目规则，一般开演前 24 小时可以申请一次。", 66),
            ("user", "……你复读呢", 95),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.74,
                "reply": "改期要看项目规则，一般开演前 24 小时可以申请一次。",
                "tokens": 1880,
            },
            {
                "reply_index": 3,
                "confidence": 0.71,
                "reply": "改期要看项目规则，一般开演前 24 小时可以申请一次。",
                "tokens": 1720,
            },
        ],
    },
    {
        "no": "C-2005",
        "intent": "退款咨询",
        "summary": "退款三天还没到账",
        "mode": "human",
        "signals": ["negative_feedback"],
        "minutes_ago": 190,
        "messages": [
            ("user", "退款都三天了还没到账，你们是不是不想退", 0),
            ("bot", "退款一般 1-3 个工作日到账，请再等等。", 13),
            ("user", "等了三天还让我等，太差了，我要投诉！", 52),
            ("agent", "您好，我是客服陈明远，这笔退款我帮您加急查一下。", 88),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.81,
                "reply": "退款一般 1-3 个工作日到账，请再等等。",
                "tokens": 1660,
            }
        ],
    },
    {
        "no": "C-2006",
        "intent": "订单咨询",
        "summary": "订单一直没处理",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 240,
        "messages": [
            ("user", "我那单怎么还没处理", 0),
            ("bot", "已为您记录，请耐心等待。", 10),
            ("user", "每次都让我耐心等待，到底什么时候能处理", 46),
            ("bot", "这边帮您催一下，有结果第一时间同步。", 58),
            ("user", "你们到底行不行啊，叫你们经理来", 92),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.79,
                "reply": "已为您记录，请耐心等待。",
                "tokens": 1420,
            },
            {
                "reply_index": 3,
                "confidence": 0.66,
                "reply": "这边帮您催一下，有结果第一时间同步。",
                "tokens": 1580,
            },
        ],
    },
    {
        "no": "C-2007",
        "intent": "票务咨询",
        "summary": "1.2 米儿童要不要买票",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 295,
        "messages": [
            ("user", "小孩1米2，要不要买票", 0),
            ("bot", "建议您查看产品详情页的入园须知。", 9),
            ("user", "详情页根本没写，等于没说", 41),
            ("bot", "抱歉，我确认一下，1.2 米以下通常免票，具体以景区现场公示为准。", 58),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.64,
                "reply": "建议您查看产品详情页的入园须知。",
                "tokens": 1380,
            },
            {
                "reply_index": 3,
                "confidence": 0.83,
                "reply": "抱歉，我确认一下，1.2 米以下通常免票，具体以景区现场公示为准。",
                "tokens": 1520,
            },
        ],
    },
    {
        "no": "C-2008",
        "intent": "发票咨询",
        "summary": "怎么开发票",
        "mode": "ai",
        "signals": ["repeat_question"],
        "minutes_ago": 350,
        "messages": [
            ("user", "发票怎么开？", 0),
            ("bot", "订单详情页可以申请电子发票。", 8),
            ("user", "发票怎么开？", 39),
            ("bot", "您可以在订单详情页点「申请发票」，填邮箱即可。", 52),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.88,
                "reply": "订单详情页可以申请电子发票。",
                "tokens": 1260,
            },
            {
                "reply_index": 3,
                "confidence": 0.9,
                "reply": "您可以在订单详情页点「申请发票」，填邮箱即可。",
                "tokens": 1340,
            },
        ],
    },
    {
        "no": "C-2009",
        "intent": "年卡咨询",
        "summary": "年卡快到期能不能延期",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 420,
        "messages": [
            ("user", "年卡快到期了，能延期不", 0),
            ("bot", "年卡延期需要看购买时的规则，我帮您查一下。", 12),
            ("user", "我买的时候没说不能延啊", 48),
            ("bot", "您这张年卡是 2025 年 3 月购买的，有效期一年。", 60),
            ("user", "那到底能不能延", 95),
            ("bot", "目前没有统一的延期政策，要看项目方安排。", 108),
            ("user", "凭证在哪儿找", 145),
            ("bot", "延期申请需要提供购买凭证。", 158),
            ("user", "还要等多久", 198),
            ("bot", "购买凭证可以在订单详情里找到。", 210),
            ("bot", "提交后一般 3 个工作日内给答复。", 246),
            ("bot", "答复会发到您下单的手机号。", 282),
            ("bot", "如果项目方不同意，也可以申请部分退款。", 318),
            ("bot", "部分退款按剩余天数折算。", 354),
            ("user", "行吧", 390),
            ("bot", "具体折算金额要以审核结果为准。", 402),
            ("user", "嗯", 426),
            ("bot", "感谢理解，后续有结果会短信通知您。", 438),
        ],
        "traces": [
            {"reply_index": 1, "confidence": 0.77, "reply": "年卡延期需要看购买时的规则，我帮您查一下。", "tokens": 1520},
            {"reply_index": 3, "confidence": 0.75, "reply": "您这张年卡是 2025 年 3 月购买的，有效期一年。", "tokens": 1600},
            {"reply_index": 5, "confidence": 0.7, "reply": "目前没有统一的延期政策，要看项目方安排。", "tokens": 1480},
            {"reply_index": 7, "confidence": 0.73, "reply": "延期申请需要提供购买凭证。", "tokens": 1320},
            {"reply_index": 9, "confidence": 0.72, "reply": "购买凭证可以在订单详情里找到。", "tokens": 1280},
            {"reply_index": 10, "confidence": 0.74, "reply": "提交后一般 3 个工作日内给答复。", "tokens": 1260},
            {"reply_index": 11, "confidence": 0.75, "reply": "答复会发到您下单的手机号。", "tokens": 1240},
            {"reply_index": 12, "confidence": 0.71, "reply": "如果项目方不同意，也可以申请部分退款。", "tokens": 1300},
            {"reply_index": 13, "confidence": 0.69, "reply": "部分退款按剩余天数折算。", "tokens": 1280},
            {"reply_index": 15, "confidence": 0.68, "reply": "具体折算金额要以审核结果为准。", "tokens": 1220},
        ],
    },
    {
        "no": "C-2010",
        "intent": "订单咨询",
        "summary": "查一下昨天买的票",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 480,
        "messages": [
            ("user", "帮我查下昨天买的票", 0),
            ("bot", "好的，麻烦提供下单手机号，我这边帮您查。", 48),
            ("user", "13800008821", 70),
            ("bot", "查到了，是 11 月 30 日的动物园亲子票，两张。", 82),
        ],
        "traces": [
            {"reply_index": 1, "confidence": 0.85, "reply": "好的，麻烦提供下单手机号，我这边帮您查。", "tokens": 1180},
            {"reply_index": 3, "confidence": 0.89, "reply": "查到了，是 11 月 30 日的动物园亲子票，两张。", "tokens": 1420},
        ],
    },
    {
        "no": "C-2011",
        "intent": "订单咨询",
        "summary": "查订单 8821 的入园时间",
        "mode": "ai",
        "signals": ["tool_error"],
        "minutes_ago": 540,
        "messages": [
            ("user", "订单8821，几点入园", 0),
            ("bot", "抱歉，查询工具调用失败，这次没能拿到订单信息，请稍后再试。", 11),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.35,
                "reply": "抱歉，查询工具调用失败，这次没能拿到订单信息，请稍后再试。",
                "reply_mode": "error",
                "tokens": 980,
                "tools": [
                    (
                        "get_order",
                        {"order_no": "8821"},
                        {"error": "工具超时"},
                    )
                ],
            }
        ],
    },
    {
        "no": "C-2012",
        "intent": "退款咨询",
        "summary": "退款金额不对，要人工",
        "mode": "waiting_human",
        "signals": ["handoff"],
        "minutes_ago": 600,
        "messages": [
            ("user", "退款金额不对，我要人工", 0),
            ("bot", "已为您转接人工客服，请稍等。", 9),
        ],
        "traces": [
            {
                "reply_index": 1,
                "confidence": 0.8,
                "reply": "已为您转接人工客服，请稍等。",
                "reply_mode": "handoff",
                "tokens": 1120,
            }
        ],
    },
    {
        "no": "C-2013",
        "intent": "退款咨询",
        "summary": "明天的票临时去不了",
        "mode": "human",
        "signals": ["ticket_rejected"],
        "minutes_ago": 660,
        "messages": [
            ("user", "临时有事，明天的票能退吗", 0),
            ("bot", "已为您提交退款申请，等待审核。", 12),
            ("user", "审核结果出来没", 300),
            ("bot", "很抱歉，供应商驳回了本次退款申请，原因是超过可退时间。", 318),
            ("agent", "您好，我是客服陈明远，驳回原因我再帮您和供应商确认一次。", 360),
        ],
        "traces": [
            {"reply_index": 1, "confidence": 0.84, "reply": "已为您提交退款申请，等待审核。", "tokens": 1360},
            {"reply_index": 3, "confidence": 0.82, "reply": "很抱歉，供应商驳回了本次退款申请，原因是超过可退时间。", "tokens": 1480},
        ],
    },
    {
        "no": "C-2014",
        "intent": "活动推荐",
        "summary": "周末有什么适合带小孩的活动",
        "mode": "ai",
        "signals": [],
        "minutes_ago": 720,
        "messages": [
            ("user", "周末有啥适合带小孩的活动", 0),
            ("bot", "这周末有亲子科学剧和动物园夜场，您想看哪类？", 10),
            ("user", "科学剧吧", 32),
            ("bot", "好的，我把场次和票价发您。", 43),
            ("bot", "周六 14:00 和周日 10:30 各一场，一大一小 ¥168。", 55),
        ],
        "traces": [
            {"reply_index": 1, "confidence": 0.91, "reply": "这周末有亲子科学剧和动物园夜场，您想看哪类？", "tokens": 1240},
            {"reply_index": 3, "confidence": 0.9, "reply": "好的，我把场次和票价发您。", "tokens": 1160},
            {"reply_index": 4, "confidence": 0.93, "reply": "周六 14:00 和周日 10:30 各一场，一大一小 ¥168。", "tokens": 1320},
        ],
    },
]


def _debug(reply_message_id: int, tools: list, tokens: int) -> dict:
    events: list[dict] = []
    observations: list[dict] = []
    for name, args, result in tools:
        events.append(
            {"type": "tool_call", "payload": {"tool": name, "args": args}}
        )
        if result.get("error"):
            events.append(
                {
                    "type": "tool_result",
                    "payload": {"tool": name, "error": result["error"]},
                    "summary": "",
                }
            )
            observations.append({"ok": False, "summary": {}})
        else:
            events.append(
                {
                    "type": "tool_result",
                    "payload": {"tool": name},
                    "summary": result.get("summary", ""),
                }
            )
            observations.append({"ok": True, "summary": {}})
    return {
        "reply_message_id": reply_message_id,
        "nodes": DEFAULT_NODES,
        "usages": [{"total_tokens": tokens}],
        "events": events,
        "snapshots": {"turn_run": {"observations": observations}},
    }


def seed_problem_examples(db: Session) -> int:
    """把示例会话补齐；已存在的会话号跳过，返回新增条数。"""
    existing = {
        row.conversation_no
        for row in db.query(ChatSession.conversation_no)
        .filter(ChatSession.conversation_no.in_([item["no"] for item in SAMPLE_SESSIONS]))
        .all()
    }
    missing = [item for item in SAMPLE_SESSIONS if item["no"] not in existing]
    if not missing:
        return 0

    owner = (
        db.query(User)
        .filter(User.employee_no == "1000001")
        .first()
    )
    now = datetime.utcnow().replace(microsecond=0)
    created = 0
    for item in missing:
        span = max(offset for _, _, offset in item["messages"])
        last_message_at = now - timedelta(minutes=item["minutes_ago"])
        started_at = last_message_at - timedelta(seconds=span)
        session = ChatSession(
            session_id=f"S-sample-{item['no'].lower()}",
            state={"mode": "done"},
            owner_id=owner.id if owner else None,
            conversation_no=item["no"],
            handling_mode=item["mode"],
            intent=item["intent"],
            request_summary=item["summary"],
            assigned_at=started_at,
            last_message_at=last_message_at,
            waiting_since=(
                last_message_at if item["mode"] == "waiting_human" else None
            ),
            unread_for_agent=1 if item["mode"] == "waiting_human" else 0,
            closed_at=None if item["mode"] == "waiting_human" else last_message_at,
            signal_keys=item["signals"],
            created_at=started_at,
        )
        db.add(session)

        messages: list[ConversationMessage] = []
        for role, content, offset in item["messages"]:
            message = ConversationMessage(
                session_id=session.session_id,
                role=role,
                content=content,
                # 人工回复要记下是谁回的：示例里都由会话负责人（客服）作答。
                actor_id=owner.id if (role == "agent" and owner) else None,
                created_at=started_at + timedelta(seconds=offset),
            )
            db.add(message)
            messages.append(message)
        db.flush()

        for spec in [trace for trace in item["traces"] if trace["reply_index"] < len(messages)]:
            message = messages[spec["reply_index"]]
            db.add(
                AgentTrace(
                    session_id=session.session_id,
                    message_id=message.id,
                    confidence=spec.get("confidence"),
                    lookup_result={},
                    verify_result=spec.get("verify") or {},
                    reply=spec["reply"],
                    reply_mode=spec.get("reply_mode") or "answer",
                    reply_meta={
                        "debug": _debug(
                            message.id,
                            spec.get("tools") or [],
                            spec.get("tokens") or 1200,
                        )
                    },
                    model="doubao-pro",
                    prompt_version="v3",
                    created_at=message.created_at,
                )
            )
        created += 1
    return created
