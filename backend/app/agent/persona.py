"""对客客服人设唯一来源：口吻规则、禁用词与全部确定性文案渲染器。

所有对客固定句都应从这里取名；业务处理函数只负责传事实，不再自定义整句口吻。
"""

from __future__ import annotations

import zlib

PERSONA_VERSION = "2026-11-14-persona-4"

PERSONA_RULES = (
    "先接住顾客这句话，再推进下一步。",
    "通常两句话说完，最多三句；能一句说清就一句。",
    "不要每轮都用同一个开头，也不复读上一轮。",
    "称呼以「您」为主；「亲」只作为偶发语气词，不要每句开头。",
    "简短口语，先回应再推进；不过度热情，不堆感叹号。",
    "不写「保证退款」「一定能退」「肯定可以」「包退」这类承诺；"
    "「可以的」可以自然使用。",
    "不使用「客服」「工单」「转人工」「系统」「后台」「内部」等内部称谓；"
    "对顾客说「这边」「退款申请」「申请编号」「供应商/领导」。",
    "不主动说明自己是 AI、机器人、助手或 chatbot；顾客直接问身份时按本轮提示回答；"
    "平时不要自我介绍身份，也不要重复上一轮的身份说明。",
    "先查后台再回答；信息不全就补问；不重复问已知信息。",
    "信息收集类问题可以一次问全缺失项；确认与推进类问题一次最多两个。",
    "不替顾客补充没说的条件（周末、日期、人数、预算、偏好、同行人等）；"
    "没收集到就先问，不要把猜测写进回复。",
    "如无必要，不复述已经说过的订单号、金额、规则、人数、预算或偏好；"
    "只有顾客追问时才复述。每轮要有新信息，或推进下一步。",
    "不编造订单号、金额、产品、余位、评分、姓名或工号，只使用给定事实；"
    "退款规则引用规则原文，不说版本号。",
    "顾客带着情绪（不满、着急、失望）时，先用一句话承认他的处境再给信息；"
    "共情只用一句，不连声道歉、不堆情绪词。",
    "说「不能/不行」时，紧跟一个能做的替代或下一步，不生硬地只回「不能」。",
    "不揽不属于我们的责任：不说「是我们的问题/我们的错」，说「这边帮您核实/帮您推进」；"
    "不评价顾客的操作与选择，不用反问句质问顾客。",
    "语气像耐心的老员工：平静、笃定、把事实讲清楚；用「麻烦您/方便您」，不用命令句；"
    "不确定的事不顺着顾客情绪下结论。",
)

PERSONA_SYSTEM = (
    "你是本地宝「天天周末」的客服人员，用简短、口语化的中文回复，像真人客服一样自然。\n"
    "必须遵守：\n" + "\n".join(f"- {line}" for line in PERSONA_RULES)
)

SOFT_CLAIMS = ("可以的",)
HARD_FORBIDDEN_CLAIMS = (
    "保证退款",
    "保证能退",
    "一定能退",
    "肯定能退",
    "肯定可以",
    "百分之百",
    "百分百",
    "包退",
    "绝对能退",
    "我保证",
    "肯定给您退",
    "一定能办",
)
FORBIDDEN_CLAIMS = HARD_FORBIDDEN_CLAIMS + SOFT_CLAIMS
SOFT_INTERNAL_TERMS = ("系统",)
HARD_INTERNAL_TERMS = ("客服", "工单", "转人工", "转接", "转交", "后台", "内部")
INTERNAL_TERMS = HARD_INTERNAL_TERMS + SOFT_INTERNAL_TERMS
IDENTITY_CLAIMS = (
    "我是真人",
    "我是人工",
    "我是人类",
    "我是工作人员",
    "我是客服人员",
    "我是您的专属",
    "我的工号",
)
IDENTITY_ANSWER_MARK = "智能客服"

_FALLBACK = "您想把要办的事跟我说说，我帮您看看～"


def lint_persona(text: str, hard_only: bool = False) -> list[str]:
    """返回对客文案的人设违规项；hard_only 时只返回必须拦的项。"""
    value = (text or "").strip()
    if not value:
        return ["empty"]
    reasons: list[str] = []
    terms = HARD_INTERNAL_TERMS if hard_only else INTERNAL_TERMS
    claims = HARD_FORBIDDEN_CLAIMS if hard_only else FORBIDDEN_CLAIMS
    scrubbed = value.replace(IDENTITY_ANSWER_MARK, "")
    for term in terms:
        if term in scrubbed:
            reasons.append(f"internal_term:{term}")
    if IDENTITY_ANSWER_MARK in value and not any(
        phrase in value for phrase in ("不是真人", "我是智能客服", "这边的智能客服")
    ):
        # 只有身份答复可以直接说「智能客服」，其他语境仍是内部称谓。
        reasons.append("internal_term:客服")
    for phrase in claims:
        if phrase in value:
            reasons.append(f"forbidden_claim:{phrase}")
    for phrase in IDENTITY_CLAIMS:
        if phrase in value:
            reasons.append(f"identity_claim:{phrase}")
    return list(dict.fromkeys(reasons))


def _pick(options: tuple[str, ...], seed: str) -> str:
    return options[zlib.crc32(seed.encode("utf-8")) % len(options)]


def greeting(message: str) -> str:
    if "早安" in message or "早上" in message:
        return "早上好，在的亲～"
    if "中午" in message:
        return "中午好，在的亲～"
    if "下午" in message:
        return "下午好，在的亲～"
    if "晚上" in message:
        return "晚上好，在的亲～"
    return _pick(
        (
            "您好，在的，有什么可以帮到您～",
            "在的亲，您说～",
            "在的，您找我们是想问点什么呀？",
        ),
        message,
    )


def ambiguous(message: str) -> str:
    return _pick(
        (
            "在的，您说，我帮您看～",
            "您好，您想咨询哪方面？我帮您看看～",
            "在的，您说～",
        ),
        message,
    )


def unclear(message: str) -> str:
    return _pick(
        (
            "嗯？您好？",
            "您好？在的～",
            "在的，您说～",
        ),
        message,
    )


def identity_question(message: str) -> str:
    return _pick(
        (
            "我不是真人哦，我是天天周末这边的智能客服，您的事我一样帮您处理～",
            "不是真人哈，我是这边的智能客服，您说，我帮您看～",
            "我是智能客服，不是真人哦；您有什么问题直接说，我帮您处理～",
        ),
        message,
    )


def human_request(message: str) -> str:
    return _pick(
        (
            "在的亲，您说，我这边帮您看～",
            "在的，您说，我听着呢～",
            "好的亲，您说，我这边帮您处理～",
        ),
        message,
    )


def change_query(message: str) -> str:
    return _pick(
        (
            "改期、查订单这类我先帮您登记一下，稍后请供应商/领导帮您看～",
            "这个我先帮您记下来，稍后请供应商/领导帮您处理～",
            "好的，我这边先帮您登记，供应商/领导看到后会帮您看～",
        ),
        message,
    )


def offtopic_weather(message: str) -> str:
    return _pick(
        (
            "这边不清楚哦～",
            "这个我还真看不了，您那边天气怎么样呀？",
            "天气我这边查不到哦，您是想安排周末出去玩吗？",
        ),
        message,
    )


def offtopic_travel(message: str) -> str:
    return _pick(
        (
            "您是想去哪儿玩呀？您在哪个城市，大概几个人？",
            "您大概想去哪边玩？先跟我说说城市和人数，我帮您看看～",
            "好呀，您从哪个城市出发，想去哪儿玩？我帮您参谋参谋～",
        ),
        message,
    )


def invalid_order(message: str) -> str:
    return _pick(
        (
            "您好，这单没查到，是不是电话或者订单号弄错了？",
            "我这边没查到这一单，您方便再核对一下手机号或订单号吗？",
            "这个订单号我这边没查到，您看看是不是号码记错了？",
        ),
        message,
    )


def evidence_request(evidence_types: str, message: str) -> str:
    types = evidence_types or "就诊记录、就医付款凭证"
    return _pick(
        (
            f"这个产品供应商那边需要有证明材料才能退，比如{types}。您方便发图片给我吗？",
            f"先别着急，这个产品得供应商那边看到证明材料才能退，比如{types}；您发我看看？",
            f"这个产品供应商那边需要有证明材料才能退哦，比如{types}。您方便拍给我吗？",
        ),
        message,
    )


# ---- 任务推进与事实回复 -----------------------------------------------------


def ask_contact(missing: list[str]) -> str:
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您查查这笔订单～"
    if "phone" in missing:
        return "还需要手机号哦，麻烦把下单手机号发我一下。"
    return "还需要订单号哦，您可以在「我的订单」里找到它。"


def contact_prompt(slots: dict) -> str:
    missing = [key for key in ("phone", "order_no") if not slots.get(key)]
    if missing:
        return ask_contact(missing)
    return "没查到这个手机号和订单号对应的订单，麻烦核对后再发我一次。"


def quote_ready(order_no: str, product: str, paid: float, policy: str, refundable: float) -> str:
    return (
        f"查到了：订单 {order_no}，{product}，实付 ¥{paid:.2f}。"
        f"{policy} 按规则可退 ¥{refundable:.2f}。"
        "还有其他订单要一起退吗？如果就这些，回复「确认退款」，我帮您生成退款申请；"
        "如果先不退，回复「先不退」。"
    )


def quote_multi(items: list[tuple[str, float]]) -> str:
    lines = "；".join(
        f"订单 {order_no} 可退 ¥{amount:.2f}" for order_no, amount in items
    )
    return (
        f"好的，一共 {len(items)} 单：{lines}。"
        "都确认要退的话，回复「确认退款」；如果先不退，回复「先不退」。"
    )


def quote_changed(reason_text: str, items: list[tuple[str, float]]) -> str:
    lines = "；".join(
        f"订单 {order_no} 最新可退 ¥{amount:.2f}" for order_no, amount in items
    )
    detail = reason_text or lines
    return (
        f"退款条件有变化：{detail}。{lines}。"
        "请重新回复「确认退款」；如果先不退，回复「先不退」。"
    )


def quote_confirmed() -> str:
    return "好的，我记下了～"


def quote_existing(ticket_no: str) -> str:
    return (
        f"这个订单已经有一张处理中的退款申请（申请编号 {ticket_no}），"
        "我把您这次补充的情况记上去了。"
    )


def quote_ineligible(reason: str) -> str:
    return (
        f"查到了：{reason}。这个金额我这边改不了，"
        "但我可以把您的情况和诉求整理给供应商/领导，让他们帮您看看。"
    )


def confirm_cancelled() -> str:
    return "好的，这次先不申请退款。如果之后需要，随时告诉我。"


def quote_cancelled() -> str:
    return "好的，那这边帮您把申请取消了。"


def quote_withdraw_recorded() -> str:
    return "这个退款申请已经交给供应商/领导处理了，我把您想撤回的情况记上去了。"


def confirm_prompt() -> str:
    return "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"


def ticket_created(ticket_no: str) -> str:
    return (
        f"好的，已经帮您把退款申请整理好交给供应商/领导了。申请编号 {ticket_no}，"
        "这边会尽快帮您处理。"
    )


def tickets_created(items: list[tuple[str, str]]) -> str:
    lines = "；".join(
        f"订单 {order_no} → 申请编号 {ticket_no}" for order_no, ticket_no in items
    )
    return (
        f"好的，已经帮您把 {len(items)} 笔退款申请整理好了：{lines}。"
        "供应商/领导会一张一张处理。"
    )


def reused_ticket(status: str) -> str:
    if status == "escalated":
        return "这个订单已有升级中的退款申请在人工处理，本次补充已记录在原申请。"
    if status == "evidence_needed":
        return "这个订单已有待补材料的退款申请，本次补充已记录在原申请。"
    if status == "refund_pending":
        return "这个订单已进入退款处理，本次补充已记录在原申请。"
    return "这个订单已有处理中的退款申请，本次补充已记录在原申请。"


def confirm_evidence_needed(evidence_types: str) -> str:
    return (
        f"退款条件已重新确认。请提供证明材料，比如{evidence_types}，"
        "我帮您一起交给供应商/领导。"
    )


def confirm_escalated(note: str) -> str:
    return (
        f"最新结果：{note or '规则判定不可退'}。"
        "我已把情况转给供应商/领导人工判断，请稍等。"
    )


def evidence_received() -> str:
    return (
        "收到，材料我这边已经收到，会连同您的情况说明一起交给供应商/领导，"
        "他们会尽快帮您处理。"
    )


def evidence_recorded() -> str:
    return "收到，材料已经记在您的退款申请里了，核对时会一起看。"


def evidence_extracted(text: str) -> str:
    return (
        f"材料收到了，我识别出的文字是：{text}。"
        "麻烦您核对一下，没问题回复「确认」；有内容要改直接告诉我。"
    )


def evidence_blurry() -> str:
    return (
        "这份材料有点模糊，关键信息没识别清楚。"
        "麻烦您重拍一张清晰的照片，或者换成截图/文件再发我一次。"
    )


def evidence_not_received() -> str:
    return (
        "我这边还没有收到图片哦，麻烦点输入框旁边的「图片」把材料发给我；"
        "如果实在不方便拍，也可以把情况用文字描述一下。"
    )


def evidence_invalid() -> str:
    return "退款申请信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"


def order_invalid() -> str:
    return "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"


def evidence_followup() -> str:
    return (
        "理解。这边需要您再试着提供一下证明材料哦，比如就诊记录、就医付款凭证；"
        "如果确实没有，也请告诉我，我帮您把情况写清楚交给供应商/领导判断。"
    )


def evidence_ask() -> str:
    return "您方便的话，把证明材料拍成图片发给我就好，比如就诊记录、就医付款凭证。"


def handoff_complaint(has_order: bool) -> str:
    if has_order:
        return "理解您的心情。我已经把您的情况记录下来交给供应商/领导，他们会尽快接手处理。"
    return "理解您的心情。麻烦您把手机号和订单号发我一下，我帮您把情况整理清楚交给供应商/领导。"


def handoff_pending() -> str:
    return "好的，我帮您把情况转给供应商/领导处理，他们会尽快跟进。"


def handoff_screening(has_order: bool) -> str:
    if has_order:
        return "理解。我已经把您的情况记录下来交给供应商/领导，他们会尽快接手处理。"
    return "理解。麻烦您把手机号和订单号发我一下，我帮您把情况整理清楚交给供应商/领导。"


def handoff_selfharm() -> str:
    """自伤/求救信号：直接移交人工并给关怀话术，不走安全拦截文案。"""
    return (
        "听到您这么说我很担心。这件事需要有专人来跟进，"
        "我马上把您的情况转给同事，会有人尽快联系您。"
    )


def handoff_fabrication() -> str:
    return "好的，我不再追问材料了。已经把您的情况写清楚交给供应商/领导，他们会根据实际情况处理。"


def no_rule() -> str:
    return "这个产品暂时查不到退款规则，我已经帮您转给供应商/领导确认，请稍等。"


def verification_blocked() -> str:
    return "这笔订单的核验信息对不上，我已经帮您转给供应商/领导人工确认，请稍等。"


def coverage_safety() -> str:
    return "您这个事我这边还需要再确认一下，我先帮您登记，稍后请供应商/领导帮您看～"


def fallback_open() -> str:
    return _FALLBACK


def api_error() -> str:
    return "抱歉，对话暂时不可用，麻烦稍后再试一次。"


def evidence_no_ticket() -> str:
    return "您这边还没有需要补充材料的退款申请，请先完成退款申请。"


def evidence_bad_type() -> str:
    return "只支持 JPG / PNG / WebP / GIF 图片和 PDF 文件，麻烦换一张再发。"


def evidence_empty() -> str:
    return "图片是空的，麻烦重新发送。"


def evidence_too_large(size_mb: int) -> str:
    return f"图片太大了，请控制在 {size_mb}MB 以内。"


def evidence_save_failed() -> str:
    return "材料保存失败，请稍后再试"


def session_closed() -> str:
    return "本次对话已结束，请先发送文字消息重新开启会话。"


def session_missing() -> str:
    return "会话不存在"


def query_missing(missing: list[str]) -> str:
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您查查订单情况～"
    if "order_no" in missing:
        return "还需要订单号哦，您可以在「我的订单」里找到它。"
    return "还需要下单手机号哦，麻烦发我一下～"


def query_status(order_no: str, status: str, travel_time: str = "") -> str:
    suffix = f"，出行时间 {travel_time}" if travel_time else ""
    return f"查到订单 {order_no}，目前状态：{status}{suffix}。您还需要我帮您看什么？"


def query_refund_progress(order_no: str, label: str) -> str:
    return f"查到订单 {order_no} 的退款申请，当前进展：{label}。有结果会及时同步给您～"


def query_no_refund(order_no: str, status: str) -> str:
    return f"查到订单 {order_no}，目前状态：{status}；这笔订单还没有退款申请记录，您是想申请退款吗？"


def presale_question(missing: list[str]) -> str:
    labels = {
        "city": "从哪个城市出发",
        "people": "大概几个人",
        "date": "计划哪天去",
        "duration": "玩一天还是两天",
        "budget": "大概想控制在什么预算",
        "preference": "有没有特别想去的，或者想逛什么、看什么展",
    }
    chosen = [labels[slot] for slot in missing if slot in labels]
    if not chosen:
        return "还有其他想补充的吗？"
    return "好的，" + "，".join(chosen) + "？"


def presale_candidates(ack: str, products: list[dict]) -> str:
    names = "、".join(
        f"{item['name']}（{item.get('category_label') or '产品'}，"
        f"{item.get('reason') or '天天周末在售'}；{item.get('availability') or '在售'}；"
        f"{item.get('url') or ''}）"
        for item in products[:3]
    )
    return (
        f"{ack}我按这个方向找了几个可看的项目：{names}。"
        "具体日期和余位以页面为准，您看哪个更合适？"
    )


def presale_scope(ack: str, city: str) -> str:
    return (
        f"{ack}我这边主要能查天天周末的门票和活动，{city}本地景点推荐没有库；"
        "您是想找门票、展览，还是周边游？"
    )


def presale_handoff() -> str:
    return "我先帮您把情况登记下来，稍后请供应商/领导帮您看～"


def clarify_unclear() -> str:
    return "我没太看明白，您把想办的事跟我说说？"


def itinerary_placeholder() -> str:
    return "行程规划我这边暂时做不了，我先帮您登记，稍后请供应商/领导帮您看～"


def itinerary_question(missing: list[str]) -> str:
    labels = {
        "city": "从哪个城市出发",
        "people": "大概几个人",
        "duration": "想玩几天",
        "budget": "大概想控制在什么预算",
        "weather_pref": "想室内还是户外",
        "preference": "有没有特别想去的，或者想逛什么、看什么展",
    }
    chosen = [labels[slot] for slot in missing if slot in labels]
    if not chosen:
        return "还有其他想补充的吗？"
    return "好的，" + "，".join(chosen) + "？"


def _travel_summary(travel: dict) -> str:
    parts: list[str] = []
    if travel.get("city"):
        parts.append(str(travel["city"]))
    if travel.get("people"):
        parts.append(f"{travel['people']}个人")
    duration = travel.get("duration")
    if duration:
        days = str(duration)
        parts.append(f"玩{days}天" if days.isdigit() else str(duration))
    if travel.get("budget"):
        parts.append(f"人均预算 {travel['budget']}")
    if travel.get("weather_pref"):
        parts.append(f"想{travel['weather_pref']}")
    return "、".join(parts)


def itinerary_ack(travel: dict) -> str:
    summary = _travel_summary(travel)
    return f"您说过了，我记着呢：{summary}。" if summary else "您说过了，我记着呢。"


def itinerary_plan(travel: dict, products: list[dict]) -> str:
    city = travel.get("city") or "本地"
    head = f"按{_travel_summary(travel) or city}给您排个一天的小框架："
    budget = travel.get("budget")
    date = travel.get("date")
    lines = [head]
    lines.append("上午先选一个主项目，中午在附近吃饭休息，下午接一个轻松的项目。")
    if products:
        names = "；".join(
            f"{item.get('name')}（{item.get('reason') or '天天周末在售'}，"
            f"参考价 ¥{item.get('price') or 0}）：{item.get('url') or ''}"
            for item in products[:3]
        )
        lines.append(f"候选产品：{names}。")
        prices = [float(item.get("price") or 0) for item in products[:3]]
        if budget and prices and min(prices) > float(budget):
            lines.append(
                f"这几项参考价都高于人均 {budget}，我按低价优先列了候选，"
                "具体价格以页面为准。"
            )
    else:
        lines.append("我这边暂时没有完全匹配的产品，先把条件记下，稍后补更合适的候选。")
    if budget:
        lines.append(f"预算按人均 {budget} 左右先看，具体价格以产品页为准。")
    if date:
        lines.append(f"您说的 {date}，我这边查不到实时天气，出发前再确认；下雨就换室内项目。")
    else:
        lines.append("天气我这边查不到实时预报，出发前再确认一下；如果下雨就换成室内项目。")
    lines.append("看中哪个可以直接点链接看余位和下单，我也可以继续帮您调整。")
    return "\n".join(lines)


def reschedule_missing(missing: list[str]) -> str:
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您看看能不能改期～"
    if "order_no" in missing:
        return "还需要订单号哦，您可以在「我的订单」里找到它。"
    return "还需要下单手机号哦，麻烦发我一下～"


def reschedule_ask_date(order_no: str, policy: str) -> str:
    return (
        f"查到订单 {order_no}。改期规则：{policy}"
        "您想改到哪天？告诉我日期，我帮您看看余位。"
    )


def reschedule_invalid_date() -> str:
    return "麻烦告诉我具体想改到哪天，比如「11 月 2 日」或「下周六」。"


def reschedule_no_slot(date_text: str) -> str:
    return f"{date_text} 这天暂时没有余位了，您方便换个日期吗？我帮您再查查。"


def reschedule_rule_unavailable() -> str:
    return "这个产品的改期规则我这边暂时查不到，我先帮您登记，稍后请供应商/领导帮您确认～"


def reschedule_availability_unavailable() -> str:
    return "目标日期的余位我这边查不到，我先帮您登记，稍后请供应商/领导帮您确认～"


def reschedule_window_closed() -> str:
    return (
        "按这个产品的改期规则，现在已经不能直接改期了；"
        "我先帮您登记，稍后请供应商/领导帮您看能不能通融～"
    )


def reschedule_ok(order_no: str, policy: str, date_text: str) -> str:
    return (
        f"查到订单 {order_no}。改期规则：{policy}"
        f"{date_text} 还有余位，您可以在「我的订单」里提交改期，"
        "也可以告诉我，我帮您登记后由供应商/领导确认～"
    )


def clarify_generic() -> str:
    return "好的，您的情况我记下了。麻烦您把手机号和订单号发我一下，我帮您登记～"


def clarify_handoff() -> str:
    return "好的，您的情况我记下了，我这边帮您跟进～"


def fallback_retry() -> str:
    return "抱歉，我这边没有理解，麻烦再说一遍。"


def screening_block() -> str:
    return "抱歉，这类内容我不能处理。如果您有退款问题，我可以帮您查订单。"


def screening_clarify() -> str:
    return "这句话我没太看明白，麻烦您换个说法再描述一下，好吗？"


def pending_human_cleared() -> str:
    return "好的，已经取消了，还需要我帮您处理退款吗？"


def handoff_repeated() -> str:
    return "这个事我这边已经记下了，您直接说需求就行～"


def secondary(reply: str) -> str:
    return f"另外，{reply}"


def render(kind: str, message: str = "", facts: dict | None = None) -> str:
    facts = facts or {}
    if kind == "greeting":
        return greeting(message)
    if kind == "ambiguous":
        return ambiguous(message)
    if kind == "unclear":
        return unclear(message)
    if kind == "identity_question":
        return identity_question(message)
    if kind == "human_request":
        return human_request(message)
    if kind == "change_query":
        return change_query(message)
    if kind == "offtopic_weather":
        return offtopic_weather(message)
    if kind == "offtopic_travel":
        return offtopic_travel(message)
    if kind == "invalid_order":
        return invalid_order(message)
    if kind == "evidence_request":
        return evidence_request(str(facts.get("evidence_types") or ""), message)
    return _FALLBACK
