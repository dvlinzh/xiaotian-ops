"""信号目录：一套定义，同时服务「信号规则」页和「会话问题诊断」。

每个信号只在这里写一次：中文名、说明、分组、参数、落到诊断里的标签。
`signals.py` 按 key 做判定，`problem_tags.py` 按 `diagnosis_tag` 出标签，
页面按 `params_schema` 自动渲染参数表单，避免三处各写一套。
"""

from __future__ import annotations

from typing import Any

GROUP_LABELS = {
    "quality": "质量",
    "experience": "体验",
    "system": "系统",
}

GROUP_ORDER = {"quality": 0, "experience": 1, "system": 2}

DEFAULT_NEGATIVE_KEYWORDS = [
    "投诉",
    "要投诉",
    "骗子",
    "垃圾",
    "态度差",
    "差评",
    "忽悠",
    "坑人",
    "12315",
    "太差",
    "气人",
]

DEFAULT_ESCALATION_KEYWORDS = [
    "到底",
    "说了几遍",
    "说了几次",
    "怎么回事",
    "经理",
    "老板",
    "别废话",
    "还要我说",
    "听不懂吗",
    "给个说法",
]

DEFAULT_UNHELPFUL_KEYWORDS = [
    "没用",
    "没帮上",
    "没解决",
    "答非所问",
    "不是我要的",
    "等于没说",
    "看不懂",
    "不明白",
]

DEFAULT_HANDOFF_KEYWORDS = [
    "转人工",
    "人工客服",
    "找人工",
    "人工服务",
    "接人工",
    "要人工",
    "转接人工",
    "人工处理",
]

DEFAULT_REAL_PERSON_KEYWORDS = [
    "真人",
    "机器人",
    "是不是人",
    "是真人吗",
    "人工智能",
    "AI客服",
    "机器客服",
    "你是机器吗",
]


def _number(
    name: str,
    label: str,
    *,
    kind: str = "int",
    default: float,
    minimum: float | None = None,
    maximum: float | None = None,
    step: float | None = None,
    unit: str = "",
    hint: str = "",
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "kind": kind,
        "default": default,
        "min": minimum,
        "max": maximum,
        "step": step,
        "unit": unit,
        "hint": hint,
    }


def _keywords(
    name: str,
    label: str,
    *,
    default: list[str],
    hint: str = "",
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "kind": "keywords",
        "default": list(default),
        "hint": hint,
    }


def _bool(
    name: str,
    label: str,
    *,
    default: bool,
    hint: str = "",
) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "kind": "bool",
        "default": default,
        "hint": hint,
    }


SIGNALS: list[dict[str, Any]] = [
    # ---------- 质量 ----------
    {
        "key": "low_confidence",
        "name_zh": "低置信回答",
        "description": "任一轮回答的置信度低于阈值，说明机器人自己也没底。",
        "group": "quality",
        "diagnosis_tag": "low_confidence",
        "diagnosis_label": "低置信回答",
        "params_schema": [
            _number(
                "threshold",
                "置信度阈值",
                kind="float",
                default=0.6,
                minimum=0.05,
                maximum=0.99,
                step=0.05,
                hint="低于这个值算低置信；默认 0.6。",
            )
        ],
        "sort_order": 10,
    },
    {
        "key": "fact_error",
        "name_zh": "事实/口径错误",
        "description": "任一轮回答的校验未通过，可能答错政策、价格或办理条件。",
        "group": "quality",
        "diagnosis_tag": "fact_error",
        "diagnosis_label": "事实/口径错误",
        "params_schema": [],
        "sort_order": 11,
    },
    {
        "key": "no_knowledge",
        "name_zh": "未检索到知识",
        "description": "检索工具调用了，但没有带回可用知识，通常意味着知识库缺口。",
        "group": "quality",
        "diagnosis_tag": "no_knowledge",
        "diagnosis_label": "未检索到知识",
        "params_schema": [],
        "sort_order": 12,
    },
    {
        "key": "ai_repeat",
        "name_zh": "AI 重复回答",
        "description": "连续两条机器人回复高度相似，说明它可能在绕圈。",
        "group": "quality",
        "diagnosis_tag": "ai_repeat",
        "diagnosis_label": "AI 重复回答",
        "params_schema": [
            _number(
                "similar_ratio",
                "相似度阈值",
                kind="float",
                default=0.82,
                minimum=0.5,
                maximum=1.0,
                step=0.01,
                hint="两条回复的相似度达到这个值算重复；默认 0.82。",
            ),
            _number(
                "min_chars",
                "最短回复字数",
                default=8,
                minimum=1,
                maximum=200,
                unit="字",
                hint="太短的回复不参与相似度判断。",
            ),
        ],
        "sort_order": 13,
    },
    # ---------- 体验 ----------
    {
        "key": "negative_feedback",
        "name_zh": "顾客不满",
        "description": "顾客消息命中不满词表（投诉、差评、骗子等）。",
        "group": "experience",
        "diagnosis_tag": "negative",
        "diagnosis_label": "顾客不满",
        "params_schema": [
            _keywords(
                "keywords",
                "不满词表",
                default=DEFAULT_NEGATIVE_KEYWORDS,
                hint="顾客消息包含任意一个词就算命中；至少保留一个。",
            )
        ],
        "sort_order": 20,
    },
    {
        "key": "escalation",
        "name_zh": "情绪升级",
        "description": "第二轮起出现逼问、施压、找上级的表达，优先级高于普通不满。",
        "group": "experience",
        "diagnosis_tag": "escalation",
        "diagnosis_label": "情绪升级",
        "params_schema": [
            _keywords(
                "keywords",
                "升级词表",
                default=DEFAULT_ESCALATION_KEYWORDS,
                hint="顾客消息包含任意一个词就算升级；至少保留一个。",
            ),
            _number(
                "min_customer_turns",
                "从第几条顾客消息开始",
                default=2,
                minimum=1,
                maximum=20,
                unit="条",
                hint="默认从第二条顾客消息开始算，避免第一句话就误判。",
            ),
        ],
        "sort_order": 21,
    },
    {
        "key": "unhelpful",
        "name_zh": "没有帮助",
        "description": "顾客明确表示没解决、答非所问或看不懂。",
        "group": "experience",
        "diagnosis_tag": "unhelpful",
        "diagnosis_label": "没有帮助",
        "params_schema": [
            _keywords(
                "keywords",
                "没帮助词表",
                default=DEFAULT_UNHELPFUL_KEYWORDS,
                hint="顾客消息包含任意一个词就算没帮助；至少保留一个。",
            )
        ],
        "sort_order": 22,
    },
    {
        "key": "repeat_question",
        "name_zh": "重复追问",
        "description": "顾客对同一句话重复发言达到阈值，机器人可能没接住。",
        "group": "experience",
        "diagnosis_tag": "repeat_question",
        "diagnosis_label": "顾客重复提问",
        "params_schema": [
            _number(
                "threshold",
                "重复阈值",
                default=2,
                minimum=1,
                maximum=20,
                unit="次",
                hint="同一句话出现到第几次算重复；默认 2 次。",
            )
        ],
        "sort_order": 23,
    },
    {
        "key": "over_turns",
        "name_zh": "超 10 轮未解决",
        "description": "机器人回复条数超过阈值，会话拖得太长。",
        "group": "experience",
        "diagnosis_tag": "over_turns",
        "diagnosis_label": "超 10 轮未解决",
        "params_schema": [
            _number(
                "max_bot_turns",
                "机器人回复上限",
                default=10,
                minimum=1,
                maximum=100,
                unit="条",
                hint="超过这个条数算超轮次；默认 10 条。",
            )
        ],
        "sort_order": 24,
    },
    {
        "key": "slow_first_reply",
        "name_zh": "首次响应超时",
        "description": "第一条顾客消息到第一条机器人回复超过阈值。",
        "group": "experience",
        "diagnosis_tag": "slow_first_reply",
        "diagnosis_label": "首次响应超时",
        "params_schema": [
            _number(
                "timeout_sec",
                "超时阈值",
                default=30,
                minimum=1,
                maximum=600,
                unit="秒",
                hint="首响超过这个秒数算超时；默认 30 秒。",
            )
        ],
        "sort_order": 25,
    },
    {
        "key": "customer_handoff_request",
        "name_zh": "顾客主动要转人工",
        "description": "顾客在非首条消息里主动要求转人工；一进来就要求的不算。",
        "group": "experience",
        "diagnosis_tag": "customer_handoff_request",
        "diagnosis_label": "顾客主动转人工",
        "params_schema": [
            _keywords(
                "keywords",
                "转人工词表",
                default=DEFAULT_HANDOFF_KEYWORDS,
                hint="顾客消息包含任意一个词就算主动要转人工；至少保留一个。",
            ),
            _bool(
                "skip_first",
                "排除第一条消息",
                default=True,
                hint="打开后，顾客一进来就说“转人工”不算，避免把初始偏好当问题。",
            ),
        ],
        "sort_order": 26,
    },
    {
        "key": "ask_real_person",
        "name_zh": "顾客问是不是真人",
        "description": "顾客询问是否为真人、机器人或 AI，说明对客服身份不放心。",
        "group": "experience",
        "diagnosis_tag": "ask_real_person",
        "diagnosis_label": "询问真人",
        "params_schema": [
            _keywords(
                "keywords",
                "询问词表",
                default=DEFAULT_REAL_PERSON_KEYWORDS,
                hint="顾客消息包含任意一个词就算询问；至少保留一个。",
            )
        ],
        "sort_order": 27,
    },
    {
        "key": "repeat_contact",
        "name_zh": "重复进线",
        "description": "同一顾客在时间窗内多次新建会话；没有手机号或顾客标识时不会命中。",
        "group": "experience",
        "diagnosis_tag": "repeat_contact",
        "diagnosis_label": "重复进线",
        "params_schema": [
            _number(
                "window_hours",
                "统计时间窗",
                default=24,
                minimum=1,
                maximum=720,
                unit="小时",
                hint="在这个时间窗内统计同一顾客的会话数。",
            ),
            _number(
                "min_sessions",
                "最少会话数",
                default=2,
                minimum=2,
                maximum=20,
                unit="次",
                hint="同一顾客达到这个会话数才算重复进线；默认 2 次。",
            ),
        ],
        "sort_order": 28,
    },
    {
        "key": "sample",
        "name_zh": "抽样兜底",
        "description": "未命中其他信号时按比例抽样，送诊断做随机质检，防止“看起来正常”的坏会话漏网。",
        "group": "experience",
        "diagnosis_tag": "sample",
        "diagnosis_label": "抽样复核",
        "params_schema": [
            _number(
                "ratio",
                "抽样比例",
                default=5,
                minimum=0,
                maximum=100,
                unit="%",
                hint="未命中其他信号时按这个比例抽样；0 表示不抽样。",
            )
        ],
        "sort_order": 29,
    },
    # ---------- 系统 ----------
    {
        "key": "handoff",
        "name_zh": "转人工",
        "description": "会话当前处于等待人工或人工处理中；这是结果标记，不控制机器人是否转人工。",
        "group": "system",
        "diagnosis_tag": "handoff",
        "diagnosis_label": "转人工",
        "params_schema": [],
        "sort_order": 30,
    },
    {
        "key": "tool_error",
        "name_zh": "工具异常",
        "description": "任意一轮工具调用报错、超时或返回为空。",
        "group": "system",
        "diagnosis_tag": "ai_failure",
        "diagnosis_label": "AI 失败",
        "params_schema": [],
        "sort_order": 31,
    },
    {
        "key": "safety_block",
        "name_zh": "安全拦截",
        "description": "安全动作命中 block 或 error，属于合规风险，优先看。",
        "group": "system",
        "diagnosis_tag": "safety_block",
        "diagnosis_label": "安全拦截",
        "params_schema": [],
        "sort_order": 32,
    },
    {
        "key": "ticket_rejected",
        "name_zh": "工单被驳回",
        "description": "会话关联的工单当前状态是已驳回。",
        "group": "system",
        "diagnosis_tag": "ticket_rejected",
        "diagnosis_label": "工单被驳回",
        "params_schema": [],
        "sort_order": 33,
    },
]


SIGNAL_BY_KEY = {item["key"]: item for item in SIGNALS}


def signal_by_key(key: str) -> dict[str, Any] | None:
    return SIGNAL_BY_KEY.get(key)


def default_params(key: str) -> dict[str, Any]:
    spec = SIGNAL_BY_KEY.get(key)
    if spec is None:
        return {}
    return {
        field["name"]: field["default"]
        for field in spec.get("params_schema", [])
    }


def default_rules() -> list[dict[str, Any]]:
    return [
        {
            "key": spec["key"],
            "name_zh": spec["name_zh"],
            "description": spec["description"],
            "enabled": True,
            "params": default_params(spec["key"]),
            "sort_order": spec["sort_order"],
        }
        for spec in SIGNALS
    ]


def diagnosis_tag_for(key: str) -> str | None:
    spec = SIGNAL_BY_KEY.get(key)
    return spec.get("diagnosis_tag") if spec else None


def diagnosis_tags() -> list[dict[str, Any]]:
    """诊断页的标签字典：顺序跟信号目录一致。"""
    return [
        {
            "key": spec["diagnosis_tag"],
            "label": spec["diagnosis_label"],
            "group": spec["group"],
            "group_label": GROUP_LABELS.get(spec["group"], ""),
            "signal_key": spec["key"],
        }
        for spec in SIGNALS
    ]
