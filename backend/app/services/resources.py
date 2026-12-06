"""资源登记：工具与技能的「代码 → 库」同步、读取与保存。

分工固定，避免两边打架：

- 代码（``TOOL_SPECS`` / ``SOPS``）定义身份：有哪些工具、读写属性、技能 id 与目标；
- 数据库只存可维护的部分：工具说明与参数说明、启用开关、技能的流程提示词。

同步只补缺口、刷新只读字段，不覆盖后台已经改过的说明文字。
"""

from __future__ import annotations

import inspect

from sqlalchemy.orm import Session

from ..agent.core import prompts as core_prompts
from ..agent.core.sops import SOPS, SOP
from ..agent.toolbox import TOOL_SPECS
from ..models import SkillDefinition, ToolDefinition, utcnow

# 技能显示名：只影响后台标题，不改运行逻辑。
SKILL_NAMES = {
    "order_query": "查订单问答",
    "refund_apply": "退款办理",
    "presale_recommend": "售前推荐",
}
# 工具显示名：列表和卡片用，未登记时回落工具名。
TOOL_NAMES = {
    "get_order": "按订单号查订单",
    "list_orders": "按手机号列候选",
    "get_product": "查产品详情",
    "check_availability": "查余位",
    "search_products": "检索产品",
    "quote_refund": "退款报价",
    "quote_reschedule": "改期报价",
    "get_ticket_status": "查售后进度",
    "search_knowledge": "查制度库",
    "create_refund_ticket": "提交退款申请",
    "cancel_refund_ticket": "撤回退款申请",
}

_TYPE_NAMES = {
    "str": "文本",
    "int": "整数",
    "float": "数字",
    "bool": "是/否",
    "datetime": "时间",
    "list": "列表",
    "dict": "对象",
}


def _type_text(annotation: object) -> str:
    if annotation is inspect.Parameter.empty:
        return "文本"
    name = getattr(annotation, "__name__", None)
    if name:
        return _TYPE_NAMES.get(name, name)
    text = str(annotation)
    for key, label in _TYPE_NAMES.items():
        if key in text:
            return label
    return "文本"


def extract_params(handler: object) -> list[dict]:
    """按 handler 签名生成参数清单；后台以此为底稿补说明。"""
    try:
        signature = inspect.signature(handler)
    except (TypeError, ValueError):
        return []
    items: list[dict] = []
    for name, param in signature.parameters.items():
        if name in ("db", "task", "session_id", "self", "cls"):
            continue
        items.append(
            {
                "name": name,
                "type": _type_text(param.annotation),
                "required": param.default is inspect.Parameter.empty,
                "desc": "",
            }
        )
    return items


def _doc_summary(handler: object) -> str:
    """取 docstring 的第一段，作为工具说明的初始值。"""
    doc = inspect.getdoc(handler) or ""
    first = doc.strip().split("\n\n")[0].strip()
    return first.replace("\n", " ")


def sync_resources(db: Session) -> dict:
    """补齐代码里新增的工具与技能，刷新只读字段；返回这次补了什么。"""
    created_tools: list[str] = []
    created_skills: list[str] = []
    refreshed: list[str] = []

    for name, spec in TOOL_SPECS.items():
        row = db.get(ToolDefinition, name)
        if row is None:
            row = ToolDefinition(
                name=name,
                description=_doc_summary(spec.handler),
                params=extract_params(spec.handler),
                access=spec.kind,
                enabled=True,
            )
            db.add(row)
            created_tools.append(name)
            continue
        # 读写属性与参数清单属于代码事实，随代码刷新；说明和开关保留后台的值。
        if row.access != spec.kind:
            row.access = spec.kind
            refreshed.append(f"{name}.access")
        if not row.params:
            row.params = extract_params(spec.handler)
            refreshed.append(f"{name}.params")

    for skill_id, sop in SOPS.items():
        row = db.get(SkillDefinition, skill_id)
        if row is None:
            row = SkillDefinition(
                id=skill_id,
                name=SKILL_NAMES.get(skill_id, skill_id),
                goal=sop.goal,
                prompt_body=core_prompts.THINK_SKILLS.get(skill_id, ""),
            )
            db.add(row)
            created_skills.append(skill_id)
            continue
        if not row.name:
            row.name = SKILL_NAMES.get(skill_id, skill_id)
            refreshed.append(f"{skill_id}.name")
        # 代码改了分册、而这份分册从没在后台发布过：以代码为准。
        # 否则线上会一直读首次导入时的旧规则，代码里后来补的条款永远不生效。
        code_body = core_prompts.THINK_SKILLS.get(skill_id, "")
        if (
            code_body
            and row.prompt_body != code_body
            and not row.published_by
            and int(row.version or 1) <= 1
            and not row.draft_body
        ):
            row.prompt_body = code_body
            refreshed.append(f"{skill_id}.prompt")
        if not row.goal:
            row.goal = sop.goal
        if not row.prompt_body:
            row.prompt_body = core_prompts.THINK_SKILLS.get(skill_id, "")

    db.flush()
    return {
        "created_tools": created_tools,
        "created_skills": created_skills,
        "refreshed": refreshed,
    }


def _usage_map() -> dict[str, list[str]]:
    """工具 → 用到它的技能 id 列表，用于「被谁引用」。"""
    usage: dict[str, list[str]] = {}
    for skill_id, sop in SOPS.items():
        for tool in sop.tools:
            usage.setdefault(tool, []).append(skill_id)
    return usage


def tool_rows(db: Session) -> list[dict]:
    usage = _usage_map()
    rows = db.query(ToolDefinition).order_by(ToolDefinition.name).all()
    out: list[dict] = []
    for row in rows:
        spec = TOOL_SPECS.get(row.name)
        out.append(
            {
                "name": row.name,
                "label": TOOL_NAMES.get(row.name, row.name),
                "description": row.description,
                "params": list(row.params or []),
                "access": row.access,
                "enabled": bool(row.enabled),
                "version": row.version,
                "used_by": usage.get(row.name, []),
                # 代码里有、库里没有（理论上同步后不会出现）标成脱管，前端要红。
                "orphan": spec is None,
                "updated_by": row.updated_by,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        )
    # 代码里有、库里没有的工具也要露出来，不能静默丢失。
    known = {row["name"] for row in out}
    for name, spec in TOOL_SPECS.items():
        if name in known:
            continue
        out.append(
            {
                "name": name,
                "label": TOOL_NAMES.get(name, name),
                "description": _doc_summary(spec.handler),
                "params": extract_params(spec.handler),
                "access": spec.kind,
                "enabled": True,
                "version": 0,
                "used_by": usage.get(name, []),
                "orphan": False,
                "updated_by": "",
                "updated_at": None,
            }
        )
    out.sort(key=lambda item: item["name"])
    return out


def tool_row(db: Session, name: str) -> dict | None:
    """单个工具；工具数量很少，全量构造后取一条即可。"""
    for item in tool_rows(db):
        if item["name"] == name:
            return item
    return None


def _display_groups(sop: SOP) -> dict:
    """技能能对客说的字段：按组返回，供后台只读展示。"""
    return {
        "基础": list(sop.base_fields),
        "使用": list(sop.usage_fields),
        "政策": list(sop.policy_fields),
        "进度": list(sop.progress_fields),
        "文档": list(sop.document_fields),
    }


def skill_rows(db: Session) -> list[dict]:
    rows = {row.id: row for row in db.query(SkillDefinition).all()}
    out: list[dict] = []
    for skill_id, sop in SOPS.items():
        row = rows.get(skill_id)
        body = row.prompt_body if row is not None and row.prompt_body else core_prompts.THINK_SKILLS.get(skill_id, "")
        draft = (row.draft_body or "") if row is not None else ""
        out.append(
            {
                "id": skill_id,
                "name": (row.name if row and row.name else SKILL_NAMES.get(skill_id, skill_id)),
                "goal": (row.goal if row and row.goal else sop.goal),
                "prompt_body": body,
                "prompt_chars": len(body),
                "draft_body": draft,
                "has_draft": bool(draft and draft != body),
                "version": row.version if row is not None else 0,
                "tools": list(sop.tools),
                "requires_order": bool(sop.requires_order),
                "max_candidates": sop.max_candidates,
                "display": _display_groups(sop),
                "published_by": row.published_by if row is not None else "",
                "published_at": row.published_at.isoformat() if row is not None and row.published_at else None,
                "draft_updated_by": row.draft_updated_by if row is not None else "",
                "draft_updated_at": row.draft_updated_at.isoformat() if row is not None and row.draft_updated_at else None,
            }
        )
    return out


def prompt_state(db: Session) -> dict:
    """think 提示词当前由谁生效：整段覆盖，还是骨架 + 分册拼装。"""
    code_body, code_version = core_prompts.CODE_PROMPTS["think"]
    active_body, active_version = core_prompts.get_system_prompt(db, "think")
    return {
        "code_version": code_version,
        "code_chars": len(code_body),
        "active_version": active_version,
        "active_chars": len(active_body),
        # 整段被后台改过：分册不参与拼装，页面要提示。
        "overridden": active_body != code_body,
        "head_chars": len(core_prompts.THINK_HEAD),
        "tail_chars": len(core_prompts.THINK_TAIL),
    }


def save_skill_draft(
    db: Session, skill_id: str, body: str, user: str = ""
) -> SkillDefinition | None:
    """存草稿：不影响线上运行的分册。"""
    row = db.get(SkillDefinition, skill_id)
    if row is None:
        return None
    row.draft_body = body
    row.draft_base_version = row.version
    row.draft_updated_by = user
    row.draft_updated_at = utcnow()
    db.flush()
    return row


def publish_skill(db: Session, skill_id: str, user: str = "") -> SkillDefinition | None:
    """发布草稿：正文落到 prompt_body，版本 +1，清空草稿。"""
    row = db.get(SkillDefinition, skill_id)
    if row is None or not row.draft_body:
        return None
    row.prompt_body = row.draft_body
    row.version = int(row.version or 0) + 1
    row.published_by = user
    row.published_at = utcnow()
    row.draft_body = ""
    row.draft_base_version = 0
    row.draft_updated_by = ""
    row.draft_updated_at = None
    db.flush()
    return row


def discard_skill_draft(db: Session, skill_id: str) -> bool:
    row = db.get(SkillDefinition, skill_id)
    if row is None or not row.draft_body:
        return False
    row.draft_body = ""
    row.draft_base_version = 0
    row.draft_updated_by = ""
    row.draft_updated_at = None
    db.flush()
    return True


def update_tool(
    db: Session,
    name: str,
    *,
    description: str | None = None,
    params: list | None = None,
    enabled: bool | None = None,
    user: str = "",
) -> ToolDefinition | None:
    row = db.get(ToolDefinition, name)
    if row is None:
        return None
    if description is not None:
        row.description = description
    if params is not None:
        row.params = params
    if enabled is not None:
        row.enabled = bool(enabled)
    row.version = int(row.version or 0) + 1
    row.updated_by = user
    db.flush()
    return row


def enabled_tool_names(db: Session) -> set[str] | None:
    """运行时用：返回被后台关掉的工具集合；没有登记行时返回 None（表示不拦截）。"""
    rows = db.query(ToolDefinition.name, ToolDefinition.enabled).all()
    if not rows:
        return None
    return {name for name, enabled in rows if not enabled}
