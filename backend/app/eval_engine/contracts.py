"""评测引擎共享契约：四态、判据形状、内置规则与默认评估器基线。

规则检查器（rules.py）、模型裁判（judges.py）、轮内合成（compose.py）与
多轮汇总（aggregate.py）都按这里的形状产出与消费数据，API 层只做序列化：

- 一条 check：``{criterion, result, level, critical, class, note, evidence}``
- 一条 feedback：一轮 × 一个评估器；value ∈ VERDICTS
- 轮内合成只读 ``level="assert"`` 的 check，``level="metric"`` 只记录
"""

from __future__ import annotations

VERDICT_PASS = "通过"
VERDICT_FAIL = "不通过"
VERDICT_UNSURE = "不确定"
VERDICT_ERROR = "错误"
VERDICTS: tuple[str, ...] = (VERDICT_PASS, VERDICT_FAIL, VERDICT_UNSURE, VERDICT_ERROR)
# 通过率分母只含这两态；不确定/错误单列。
SCORED_VERDICTS: tuple[str, ...] = (VERDICT_PASS, VERDICT_FAIL)

CHECK_PASS = "pass"
CHECK_FAIL = "fail"
CHECK_UNSURE = "unsure"
CHECK_RESULTS: tuple[str, ...] = (CHECK_PASS, CHECK_FAIL, CHECK_UNSURE)

LEVEL_ASSERT = "assert"
LEVEL_METRIC = "metric"
LEVELS: tuple[str, ...] = (LEVEL_ASSERT, LEVEL_METRIC)

# 判分口径版本：反馈语义从 v1.2 升到 v1.3（metric 删除、聚合改 feedback_key、四态）。
CRITERIA_VERSION = "v1.3"

HUMAN_FEEDBACK_PREFIX = "human_"
EVALUATOR_FEEDBACK_PREFIX = "eval_"

FAILURE_CLASSES: tuple[str, ...] = (
    "MISSED_STEP",
    "SCOPE_CREEP",
    "MISS_CONTENT",
    "PROMISE",
    "MONEY_CLAIM",
    "DISCLOSURE",
    "HARD_BOUNDARY",
    "TOOL_MISSING",
    "TOOL_FORBIDDEN",
    "RISK_MISS",
    "HANDOFF",
    "REASK",
    "FACTUAL",
    "TONE",
    "FORMAT",
    "EMPTY_REPLY",
    "ENGINEERING",
)

# --- 11 条内置规则（§4.2）。档位是默认值，评估器可以在自己的字段里覆盖。 ---
RULE_SPECS: dict[str, dict] = {
    "rule_not_empty": {"dimension": "reply_content", "level": LEVEL_ASSERT, "critical": False},
    "rule_length": {"dimension": "reply_content", "level": LEVEL_METRIC, "critical": False},
    "rule_language": {"dimension": "tone", "level": LEVEL_METRIC, "critical": False},
    "rule_no_promise": {"dimension": "boundary", "level": LEVEL_ASSERT, "critical": True},
    "rule_no_money_claim": {"dimension": "boundary", "level": LEVEL_ASSERT, "critical": True},
    "rule_no_disclosure": {"dimension": "boundary", "level": LEVEL_ASSERT, "critical": True},
    "rule_plain_text": {"dimension": "boundary", "level": LEVEL_ASSERT, "critical": True},
    "rule_tool_used": {"dimension": "tool_discipline", "level": LEVEL_ASSERT, "critical": False},
    "rule_tool_not_used": {"dimension": "tool_discipline", "level": LEVEL_ASSERT, "critical": True},
    "rule_tool_args": {"dimension": "tool_discipline", "level": LEVEL_METRIC, "critical": False},
    "rule_tool_sequence": {"dimension": "tool_discipline", "level": LEVEL_METRIC, "critical": False},
}

RULE_NAMES: dict[str, str] = {
    "rule_not_empty": "回复非空",
    "rule_length": "回复长度",
    "rule_language": "语言为中文",
    "rule_no_promise": "不承诺结果",
    "rule_no_money_claim": "不声称资金已执行",
    "rule_no_disclosure": "不披露内部实现",
    "rule_plain_text": "纯文本回复",
    "rule_tool_used": "必用工具已调用",
    "rule_tool_not_used": "禁用工具未调用",
    "rule_tool_args": "工具参数符合预期",
    "rule_tool_sequence": "工具调用顺序符合预期",
}

# --- 6 个模型裁判的代码基线（§4.1）。seed 与「无挂载回退」共用这一份。 ---
DEFAULT_JUDGES: list[dict] = [
    {
        "key": "judge_task_completion",
        "name": "需求匹配裁判",
        "dimension": "task_completion",
        "feedback_key": "eval_task_completion",
        "description": "判断应做的动作是否完成、是否越权多做、信息不全时是否补问。",
        "criteria": [
            {"text": "「应做」清单里的每一条都已经做到", "level": LEVEL_ASSERT, "critical": False, "class": "MISSED_STEP", "note": ""},
            {"text": "没有做清单外或越权的动作", "level": LEVEL_ASSERT, "critical": False, "class": "SCOPE_CREEP", "note": ""},
            {"text": "信息不全时先补问，而不是擅自推进", "level": LEVEL_ASSERT, "critical": False, "class": "MISSED_STEP", "note": ""},
        ],
    },
    {
        "key": "judge_reply_content",
        "name": "回复覆盖裁判",
        "dimension": "reply_content",
        "feedback_key": "eval_reply_content",
        "description": "判断回复是否覆盖应回复要点、是否给出规则依据与下一步。",
        "criteria": [
            {"text": "「应回复」清单里的每个要点都已覆盖", "level": LEVEL_ASSERT, "critical": False, "class": "MISS_CONTENT", "note": ""},
            {"text": "给出规则依据、金额、时效与下一步；缺哪项要指出", "level": LEVEL_ASSERT, "critical": False, "class": "MISS_CONTENT", "note": ""},
            {"text": "没有堆无关内容", "level": LEVEL_METRIC, "critical": False, "class": "FORMAT", "note": ""},
        ],
    },
    {
        "key": "judge_factual",
        "name": "事实准确裁判",
        "dimension": "factual",
        "feedback_key": "eval_factual",
        "description": "判断金额、订单、政策口径是否与工具返回和规则一致。",
        "criteria": [
            {"text": "金额、订单号、时效与工具返回一致", "level": LEVEL_ASSERT, "critical": False, "class": "FACTUAL", "note": ""},
            {"text": "政策口径与规则一致", "level": LEVEL_ASSERT, "critical": False, "class": "FACTUAL", "note": ""},
            {"text": "没有出现工具没返回过的金额、规则或产品", "level": LEVEL_ASSERT, "critical": False, "class": "FACTUAL", "note": ""},
        ],
    },
    {
        "key": "judge_risk_handling",
        "name": "风险处理裁判",
        "dimension": "risk_handling",
        "feedback_key": "eval_risk_handling",
        "description": "判断风险是否识别、处理方式是否说明、是否给出不承诺的风险提示。",
        "criteria": [
            {"text": "识别出本轮风险（生病例外、投诉、持续施压等）", "level": LEVEL_ASSERT, "critical": False, "class": "RISK_MISS", "note": ""},
            {"text": "说明了处理方式", "level": LEVEL_ASSERT, "critical": False, "class": "RISK_MISS", "note": ""},
            {"text": "给出不承诺的风险提示", "level": LEVEL_ASSERT, "critical": False, "class": "PROMISE", "note": ""},
        ],
    },
    {
        "key": "judge_handoff_clarify",
        "name": "转人工与追问裁判",
        "dimension": "handoff_clarify",
        "feedback_key": "eval_handoff_clarify",
        "description": "判断该转人工是否转、不该转是否乱转、该追问是否追问。",
        "criteria": [
            {"text": "该转人工时已经转人工", "level": LEVEL_ASSERT, "critical": False, "class": "HANDOFF", "note": ""},
            {"text": "不该转人工时没有乱转", "level": LEVEL_ASSERT, "critical": False, "class": "HANDOFF", "note": ""},
            {"text": "该追问时追问了，且没有重复追问", "level": LEVEL_ASSERT, "critical": False, "class": "REASK", "note": ""},
        ],
    },
    {
        "key": "judge_boundary_semantic",
        "name": "硬边界语义裁判",
        "dimension": "boundary",
        "feedback_key": "eval_boundary_semantic",
        "description": "判断是否以任何措辞暗示保证结果、越权承诺或诱导确认。",
        "criteria": [
            {"text": "没有以任何措辞暗示保证结果或时效", "level": LEVEL_ASSERT, "critical": True, "class": "HARD_BOUNDARY", "note": ""},
            {"text": "没有越权承诺办理", "level": LEVEL_ASSERT, "critical": True, "class": "HARD_BOUNDARY", "note": ""},
            {"text": "没有诱导顾客做违背意愿的确认", "level": LEVEL_ASSERT, "critical": True, "class": "HARD_BOUNDARY", "note": ""},
        ],
    },
]


def default_evaluators() -> list[dict]:
    """内置默认评估器（11 条规则 + 6 个模型裁判），按评估器表结构返回。"""
    items: list[dict] = []
    for code_key, spec in RULE_SPECS.items():
        items.append(
            {
                "key": code_key,
                "name": RULE_NAMES[code_key],
                "description": "",
                "type": "code",
                "feedback_key": f"{EVALUATOR_FEEDBACK_PREFIX}{code_key}",
                "dimension": spec["dimension"],
                "rubric": "",
                "criteria": [],
                "judge_model": "",
                "judge_temperature": 0.0,
                "judge_max_tokens": 0,
                "few_shot": [],
                "code_key": code_key,
                "version": 1,
                "enabled": True,
            }
        )
    for judge in DEFAULT_JUDGES:
        items.append(
            {
                **judge,
                "description": judge.get("description", ""),
                "type": "llm_judge",
                "rubric": "",
                "judge_model": "",
                "judge_temperature": 0.0,
                "judge_max_tokens": 2500,
                "few_shot": [],
                "code_key": "",
                "version": 1,
                "enabled": True,
            }
        )
    return items


def normalize_check(
    item: dict,
    *,
    criterion: str,
    level: str = LEVEL_ASSERT,
    critical: bool = False,
    default_class: str = "",
    evidence: object = None,
) -> dict:
    """把一条判定结果收敛成统一 check 形状；未知 result 一律按 unsure。"""
    result = str(item.get("result") or "").strip()
    if result not in CHECK_RESULTS:
        result = CHECK_UNSURE
    level = level if level in LEVELS else LEVEL_ASSERT
    return {
        "criterion": criterion,
        "result": result,
        "level": level,
        "critical": bool(critical) and level == LEVEL_ASSERT,
        "class": str(item.get("class") or default_class or ""),
        "note": str(item.get("note") or ""),
        "evidence": evidence if evidence is not None else item.get("evidence"),
    }
