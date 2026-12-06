"""评测数据集、分组与样例：LangSmith 式的 Dataset / Split / Example 三层。

- **Dataset**：唯一一份用例，只有「客服评测集」一个。
- **Split（分组）**：数据集内部的命名子集，一条用例可同时属于多个。
- **Example**：一条用例 = 输入 + 期望 + 元信息。期望分「应做」（过程类）
  与「应回复 / 硬边界」（结果类），每条带 level / critical 两个标签：
  level 决定影不影响判定，critical 决定是否一票否决。

期望结构化之后，读取时投影成旧扁平结构喂给现有裁判（`eval_cases.py`），
判分引擎本轮不动。
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EvalDataset, EvalExample, EvalExampleVersion, User, utcnow
from ..security import require_roles

router = APIRouter(prefix="/api/eval", tags=["eval"])

# 回收站保留天数：删除先进站，超期自动彻底删除。
RECYCLE_DAYS = 7

# 期望条目的标签取值：level 决定影不影响判定，critical 决定是否一失败即不通过并短路。
LEVELS = ("assert", "metric")

# 能力约束可勾选的能力清单：技能（skill）与工具（tool）。
# 名字与说明都对着后端代码写，改代码时这里要跟着改。
#   kind   能力类别：skill 是对外的业务能力，tool 是具体调用的工具
#   name   代码里的真名，判分时按这个名比对
#   label  中文名
#   desc   一句话说明它能做什么
CAPABILITIES = (
    {
        "kind": "skill",
        "name": "order_query",
        "label": "订单查询",
        "desc": "查订单、退款进度、政策与产品信息，只读不改。",
    },
    {
        "kind": "skill",
        "name": "refund_apply",
        "label": "退款办理",
        "desc": "提交与撤回退款申请，会写工单。",
    },
    {
        "kind": "skill",
        "name": "presale_recommend",
        "label": "售前推荐",
        "desc": "按条件推荐可售产品，只读。",
    },
    {
        "kind": "tool",
        "name": "get_order",
        "label": "查订单",
        "desc": "按订单号定位订单，手机号可选但给了必须匹配。",
    },
    {
        "kind": "tool",
        "name": "list_orders",
        "label": "列候选订单",
        "desc": "按手机号列候选订单，不做身份校验。",
    },
    {
        "kind": "tool",
        "name": "get_product",
        "label": "查产品",
        "desc": "查产品类型、票面价、页面链接、入园方式。",
    },
    {
        "kind": "tool",
        "name": "check_availability",
        "label": "查余位与价格",
        "desc": "查某产品某天的余位，只读、不锁库存。",
    },
    {
        "kind": "tool",
        "name": "search_products",
        "label": "搜产品",
        "desc": "按城市、品类、价格筛产品。",
    },
    {
        "kind": "tool",
        "name": "quote_refund",
        "label": "退款报价",
        "desc": "按规则算可退金额与手续费，只读、不建单。",
    },
    {
        "kind": "tool",
        "name": "quote_reschedule",
        "label": "改期报价",
        "desc": "算改期到目标日期的差价，只读。",
    },
    {
        "kind": "tool",
        "name": "get_ticket_status",
        "label": "查退款进度",
        "desc": "按订单号或工单号查退款处理进度。",
    },
    {
        "kind": "tool",
        "name": "search_knowledge",
        "label": "查知识库",
        "desc": "全文检索仓库里的 Markdown 文档。",
    },
    {
        "kind": "tool",
        "name": "create_refund_ticket",
        "label": "提交退款申请",
        "desc": "建退款工单，会写数据。",
    },
    {
        "kind": "tool",
        "name": "cancel_refund_ticket",
        "label": "撤回退款申请",
        "desc": "撤回未决策的退款工单，会改数据。",
    },
)

TOOL_NAMES = tuple(item["name"] for item in CAPABILITIES if item["kind"] == "tool")
CAPABILITY_NAMES = tuple(item["name"] for item in CAPABILITIES)

# 每条用例最多保留的历史版本数。
MAX_VERSIONS = 5

_SCALAR_FIELDS = (
    "name",
    "goal",
    "difficulty",
    "risk",
    "source",
    "source_session_id",
    "creator",
    "is_standard",
    "is_regression",
    "is_adversarial",
)


class EvalDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class EvalExampleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    goal: str = ""
    # 家（一例一集）：LangSmith 一场景一集。
    dataset_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default_factory=list)
    difficulty: str = ""
    risk: str = ""
    source: str = ""
    source_session_id: str = ""
    creator: str = ""
    is_standard: bool = False
    is_regression: bool = False
    is_adversarial: bool = False
    keywords: list[str] = Field(default_factory=list)
    cited_policies: list[str] = Field(default_factory=list)
    expected_output: dict | None = None
    few_shot: list[dict] = Field(default_factory=list)


class EvalExamplePatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    goal: str | None = None
    dataset_id: str | None = None
    difficulty: str | None = None
    risk: str | None = None
    source: str | None = None
    source_session_id: str | None = None
    creator: str | None = None
    is_standard: bool | None = None
    is_regression: bool | None = None
    is_adversarial: bool | None = None
    keywords: list[str] | None = None
    cited_policies: list[str] | None = None
    input: dict | None = None
    expected_output: dict | None = None
    few_shot: list[dict] | None = None


def _next_version(version: str) -> str:
    """版本号只递增小版本：v1.3 → v1.4。"""
    match = re.match(r"^v(\d+)\.(\d+)$", (version or "").strip())
    if not match:
        return "v1.1"
    return f"v{int(match.group(1))}.{int(match.group(2)) + 1}"


def _expected_out(expected: dict) -> dict:
    """期望的对外结构：能力约束 + 参考答案。"""
    return {
        "must_use": [str(item) for item in (expected.get("must_use") or [])],
        "must_not_use": [str(item) for item in (expected.get("must_not_use") or [])],
        "reference": str(expected.get("reference") or ""),
    }


FEW_SHOT_VERDICTS = ("pass", "fail", "unsure")


def _clean_list(values: object, label: str) -> list[str]:
    """关键词 / 引用制度：去空、去重、保序，单条不超过 60 字，最多 20 条。"""
    if not isinstance(values, list):
        raise HTTPException(status_code=400, detail=f"{label}必须是列表")
    result: list[str] = []
    for item in values:
        text = str(item or "").strip()
        if not text or text in result:
            continue
        if len(text) > 60:
            raise HTTPException(status_code=400, detail=f"{label}单条不能超过 60 字")
        result.append(text)
    if len(result) > 20:
        raise HTTPException(status_code=400, detail=f"{label}最多 20 条")
    return result


def _validate_few_shot(items: object) -> list[dict]:
    """参考示例条目：{input, output, verdict, reason}，verdict 与裁判输出契约同词表。"""
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="参考示例必须是列表")
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="参考示例条目格式不正确")
        verdict = str(item.get("verdict") or "").strip().lower()
        if verdict not in FEW_SHOT_VERDICTS:
            raise HTTPException(
                status_code=400, detail=f"参考示例结论只能是 pass / fail / unsure：{verdict or '（空）'}"
            )
        result.append(
            {
                "input": str(item.get("input") or "").strip(),
                "output": str(item.get("output") or "").strip(),
                "verdict": verdict,
                "reason": str(item.get("reason") or "").strip(),
            }
        )
    return result


def _few_shot_out(items: object) -> list[dict]:
    return [item for item in (items or []) if isinstance(item, dict)]


def _dataset_out(dataset: EvalDataset, example_count: int) -> dict:
    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description or "",
        "example_count": example_count,
        "revision": int(dataset.revision or 1),
        "created_at": dataset.created_at.isoformat() if dataset.created_at else None,
        "updated_at": dataset.updated_at.isoformat() if dataset.updated_at else None,
    }


def _bump_dataset_revision(db: Session, dataset_id: str) -> None:
    """用例内容变了，所属数据集 revision +1；一次请求只加一次。"""
    dataset = db.get(EvalDataset, dataset_id)
    if dataset is not None:
        dataset.revision = int(dataset.revision or 1) + 1


def _example_out(example: EvalExample, dataset_names: dict[str, str] | None = None) -> dict:
    payload = example.input_payload or {}
    names = dataset_names or {}
    return {
        "id": example.id,
        "dataset_id": example.dataset_id,
        "dataset_name": names.get(example.dataset_id, ""),
        "name": example.name,
        "goal": example.goal or "",
        "difficulty": example.difficulty or "",
        "risk": example.risk or "",
        "source": example.source or "",
        "source_session_id": example.source_session_id or "",
        "creator": example.creator or "",
        "created_label": example.created_label or "",
        "is_standard": bool(example.is_standard),
        "is_regression": bool(example.is_regression),
        "is_adversarial": bool(example.is_adversarial),
        "keywords": [str(item) for item in (example.keywords or [])],
        "cited_policies": [str(item) for item in (example.cited_policies or [])],
        "version": example.version or "",
        "prev_version": example.prev_version or "",
        "input": {
            "history": [
                {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or "")}
                for turn in (payload.get("history") or [])
                if isinstance(turn, dict)
            ],
            "message": str(payload.get("message") or ""),
        },
        "expected_output": _expected_out(example.expected_output or {}),
        "few_shot": _few_shot_out(example.few_shot),
    }


def _snapshot_of(example: EvalExample) -> dict:
    """版本快照：存这一版的内容，供 diff 与回滚用。"""
    return {
        "name": example.name,
        "goal": example.goal or "",
        "dataset_id": example.dataset_id,
        "difficulty": example.difficulty or "",
        "risk": example.risk or "",
        "source": example.source or "",
        "source_session_id": example.source_session_id or "",
        "creator": example.creator or "",
        "is_standard": bool(example.is_standard),
        "is_regression": bool(example.is_regression),
        "is_adversarial": bool(example.is_adversarial),
        "keywords": [str(item) for item in (example.keywords or [])],
        "cited_policies": [str(item) for item in (example.cited_policies or [])],
        "input_payload": dict(example.input_payload or {}),
        "expected_output": dict(example.expected_output or {}),
        "few_shot": list(example.few_shot or []),
    }


def _dataset_name_map(db: Session) -> dict[str, str]:
    return {row.id: row.name for row in db.query(EvalDataset).all()}


# 版本只跟内容走：标准/回归/对抗标记可以随时改，不算新版本
_CONTENT_KEYS = (
    "name",
    "goal",
    "dataset_id",
    "difficulty",
    "risk",
    "source",
    "source_session_id",
    "creator",
    "input_payload",
    "expected_output",
    "few_shot",
    "keywords",
    "cited_policies",
)


def _content_from_snapshot(snapshot: dict) -> dict:
    return {key: snapshot.get(key) for key in _CONTENT_KEYS}


def _content_of(example: EvalExample) -> dict:
    return _content_from_snapshot(_snapshot_of(example))


def _prune_versions(db: Session, example_id: str) -> None:
    """每条用例最多保留最近 MAX_VERSIONS 个版本。"""
    rows = (
        db.query(EvalExampleVersion)
        .filter(EvalExampleVersion.example_id == example_id)
        .order_by(EvalExampleVersion.id.desc())
        .all()
    )
    for stale in rows[MAX_VERSIONS:]:
        db.delete(stale)


def _record_version(
    db: Session,
    example: EvalExample,
    note: str,
) -> None:
    """记下这一版的内容。"""
    db.add(
        EvalExampleVersion(
            example_id=example.id,
            version=example.version or "v1.0",
            note=note,
            snapshot=_snapshot_of(example),
        )
    )
    db.flush()
    _prune_versions(db, example.id)


def _validate_tools(values: list, field: str) -> None:
    for value in values:
        name = str(value or "").strip()
        if name not in CAPABILITY_NAMES:
            raise HTTPException(status_code=400, detail=f"未知的能力名：{name}（{field}）")


def _validate_expected(expected: dict) -> None:
    _validate_tools(expected.get("must_use") or [], "期望使用能力")
    _validate_tools(expected.get("must_not_use") or [], "期望不使用能力")


@router.get("/datasets")
def list_datasets(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """数据集列表：一场景一集（LangSmith 语义）；回收站里的不出现。"""
    _purge_overdue(db)
    rows = (
        db.query(EvalDataset)
        .filter(EvalDataset.deleted_at.is_(None))
        .order_by(EvalDataset.created_at, EvalDataset.id)
        .all()
    )
    example_counts = dict(
        db.query(EvalExample.dataset_id, func.count(EvalExample.id))
        .group_by(EvalExample.dataset_id)
        .all()
    )
    return {
        "datasets": [
            _dataset_out(row, int(example_counts.get(row.id, 0) or 0))
            for row in rows
        ]
    }


def _examples_payload(db: Session, dataset_id: str | None) -> dict:
    names = _dataset_name_map(db)
    query = db.query(EvalExample)
    if dataset_id:
        rows = [row for row in query.order_by(EvalExample.id).all() if row.dataset_id == dataset_id]
    else:
        rows = query.order_by(EvalExample.id).all()
    return {"examples": [_example_out(row, names) for row in rows]}


@router.get("/examples/stats")
def example_stats(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """用例标记的道数：开发者页「当前在线配置」用。"""
    rows = db.query(
        EvalExample.is_standard,
        EvalExample.is_regression,
        EvalExample.is_adversarial,
    ).all()
    return {
        "total": len(rows),
        "standard": sum(1 for row in rows if row[0]),
        "regression": sum(1 for row in rows if row[1]),
        "adversarial": sum(1 for row in rows if row[2]),
    }


@router.get("/examples")
def list_examples(
    dataset_id: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """用例列表；传 dataset_id 只看某个数据集的（=家）。"""
    return _examples_payload(db, dataset_id)


@router.get("/examples/{example_id}")
def get_example(
    example_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """单条用例。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    return {"example": _example_out(row, _dataset_name_map(db))}


@router.post("/datasets")
def create_dataset(
    payload: EvalDatasetCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """新建数据集。"""
    name = payload.name.strip()
    existing = (
        db.query(EvalDataset)
        .filter(EvalDataset.name == name, EvalDataset.deleted_at.is_(None))
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=400, detail=f"评测集「{name}」已存在")
    code = uuid.uuid4().hex[:8].upper()
    dataset = EvalDataset(
        id=f"G-{code}",
        name=name,
        description=payload.description.strip(),
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return {"dataset": _dataset_out(dataset, 0)}


@router.patch("/datasets/{dataset_id}")
def patch_dataset(
    dataset_id: str,
    payload: EvalDatasetCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """改数据集的名字与说明。"""
    row = db.get(EvalDataset, dataset_id)
    if row is None:
        raise HTTPException(status_code=404, detail="评测集不存在")
    if payload.name.strip():
        row.name = payload.name.strip()
    row.description = payload.description.strip()
    db.commit()
    db.refresh(row)
    return {"dataset": _dataset_out(row, 0)}


def _hard_delete_dataset(db: Session, row: EvalDataset) -> None:
    """彻底删除：连带用例与版本记录一起删。"""
    example_ids = [
        item.id
        for item in db.query(EvalExample).filter(EvalExample.dataset_id == row.id).all()
    ]
    if example_ids:
        db.query(EvalExampleVersion).filter(
            EvalExampleVersion.example_id.in_(example_ids)
        ).delete(synchronize_session=False)
    db.query(EvalExample).filter(EvalExample.dataset_id == row.id).delete(
        synchronize_session=False
    )
    db.delete(row)


def _purge_overdue(db: Session) -> int:
    """把站内到期的数据集彻底删除，返回清掉的数量；列表与回收站打开时都扫一遍。"""
    rows = (
        db.query(EvalDataset)
        .filter(
            EvalDataset.deleted_at.is_not(None),
            EvalDataset.purge_at.is_not(None),
            EvalDataset.purge_at <= utcnow(),
        )
        .all()
    )
    for row in rows:
        _hard_delete_dataset(db, row)
    if rows:
        db.commit()
    return len(rows)


@router.delete("/datasets/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删数据集：先进回收站保留 7 天，到期自动彻底删除。"""
    row = db.get(EvalDataset, dataset_id)
    if row is None:
        raise HTTPException(status_code=404, detail="评测集不存在")
    now = utcnow()
    row.deleted_at = now
    row.purge_at = now + timedelta(days=RECYCLE_DAYS)
    db.commit()
    return {"deleted": dataset_id, "purge_at": row.purge_at.isoformat() if row.purge_at else None}


@router.get("/datasets/recycle-bin")
def list_recycle_bin(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """回收站：已删除、还没到期的数据集；打开时顺手清掉到期的。"""
    _purge_overdue(db)
    rows = (
        db.query(EvalDataset)
        .filter(EvalDataset.deleted_at.is_not(None))
        .order_by(EvalDataset.purge_at, EvalDataset.id)
        .all()
    )
    counts = dict(
        db.query(EvalExample.dataset_id, func.count(EvalExample.id))
        .group_by(EvalExample.dataset_id)
        .all()
    )
    now = utcnow()
    return {
        "items": [
            {
                "id": row.id,
                "name": row.name,
                "description": row.description,
                "example_count": int(counts.get(row.id, 0) or 0),
                "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
                "purge_at": row.purge_at.isoformat() if row.purge_at else None,
                "days_left": max(0, (row.purge_at - now).days) if row.purge_at else 0,
            }
            for row in rows
        ]
    }


@router.post("/datasets/{dataset_id}/restore")
def restore_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """从回收站恢复数据集。"""
    row = db.get(EvalDataset, dataset_id)
    if row is None or row.deleted_at is None:
        raise HTTPException(status_code=404, detail="回收站里没有这个评测集")
    row.deleted_at = None
    row.purge_at = None
    db.commit()
    return {"restored": dataset_id}


@router.delete("/datasets/{dataset_id}/purge")
def purge_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """彻底删除（回收站里二次确认后调用），不可恢复。"""
    row = db.get(EvalDataset, dataset_id)
    if row is None:
        raise HTTPException(status_code=404, detail="评测集不存在")
    _hard_delete_dataset(db, row)
    db.commit()
    return {"purged": dataset_id}


@router.post("/examples")
def create_example(
    payload: EvalExampleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """新建用例：住一个数据集（家）。"""
    if not payload.creator.strip():
        payload.creator = user.name or ""
    example = create_example_row(db, payload)
    db.commit()
    db.refresh(example)
    return {"example": _example_out(example, _dataset_name_map(db))}


def create_example_row(
    db: Session, payload: EvalExampleCreate, *, version_note: str = "新建"
) -> EvalExample:
    """写一条用例并记账（版本快照 + 数据集 revision +1），不 commit。

    诊断页「转评测集」复用这一段：两条入口写出来的用例必须长得一样，
    否则同一个数据集里会出现两种口径的题。
    """
    dataset = db.get(EvalDataset, payload.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=400, detail="评测集不存在")
    expected_output = {
        "must_use": [],
        "must_not_use": [],
        "reference": "",
    }
    expected_output.update(payload.expected_output or {})
    _validate_expected(expected_output)
    example = EvalExample(
        id=f"X-{uuid.uuid4().hex[:6].upper()}",
        dataset_id=dataset.id,
        name=payload.name.strip(),
        goal=payload.goal.strip(),
        difficulty=payload.difficulty.strip(),
        risk=payload.risk.strip(),
        source=payload.source.strip() or "后台新建",
        source_session_id=payload.source_session_id.strip(),
        creator=payload.creator.strip(),
        created_label=(utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d"),
        version="v1.0",
        prev_version="",
        input_payload={
            "history": [
                {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or "")}
                for turn in payload.history
                if isinstance(turn, dict)
            ],
            "message": payload.message.strip(),
        },
        expected_output=expected_output,
        few_shot=_validate_few_shot(payload.few_shot),
        is_standard=bool(payload.is_standard),
        is_regression=bool(payload.is_regression),
        is_adversarial=bool(payload.is_adversarial),
        keywords=_clean_list(payload.keywords, "关键词"),
        cited_policies=_clean_list(payload.cited_policies, "引用制度"),
    )
    db.add(example)
    db.flush()
    _record_version(db, example, version_note)
    _bump_dataset_revision(db, example.dataset_id)
    return example


@router.patch("/examples/{example_id}")
def patch_example(
    example_id: str,
    payload: EvalExamplePatch,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """改用例：内容真变了才递增版本，并记下这一版的内容。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="用例不存在")

    before = _content_of(row)
    fields = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    for field in _SCALAR_FIELDS:
        if field in fields:
            setattr(row, field, fields[field])
    if "dataset_id" in fields:
        target = db.get(EvalDataset, str(fields["dataset_id"]))
        if target is None:
            raise HTTPException(status_code=400, detail="评测集不存在")
        row.dataset_id = target.id
    if "input" in fields:
        merged = dict(row.input_payload or {})
        merged.update(fields["input"])
        row.input_payload = merged
    if "expected_output" in fields:
        merged = dict(row.expected_output or {})
        merged.update(fields["expected_output"])
        _validate_expected(merged)
        row.expected_output = merged
    if "few_shot" in fields:
        row.few_shot = _validate_few_shot(fields["few_shot"])
    if "keywords" in fields:
        row.keywords = _clean_list(fields["keywords"], "关键词")
    if "cited_policies" in fields:
        row.cited_policies = _clean_list(fields["cited_policies"], "引用制度")

    # 保存时没有实际改动就不算新版本：不动版本号、不记历史、不加 revision
    if fields and _content_of(row) != before:
        old_version = row.version or "v1.0"
        row.prev_version = f"上一版 {old_version}"
        row.version = _next_version(old_version)
        db.flush()
        _record_version(db, row, "编辑")
        _bump_dataset_revision(db, row.dataset_id)

    db.commit()
    db.refresh(row)
    return {"example": _example_out(row, _dataset_name_map(db))}


@router.delete("/examples/{example_id}")
def delete_example(
    example_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删用例，连带它的版本记录。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    db.query(EvalExampleVersion).filter(
        EvalExampleVersion.example_id == example_id
    ).delete(synchronize_session=False)
    _bump_dataset_revision(db, row.dataset_id)
    db.delete(row)
    db.commit()
    return {"deleted": example_id}


@router.get("/examples/{example_id}/versions")
def list_versions(
    example_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """这条用例的历史版本（最新在前）。只改标记的版本不占位置。"""
    if db.get(EvalExample, example_id) is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    rows = (
        db.query(EvalExampleVersion)
        .filter(EvalExampleVersion.example_id == example_id)
        .order_by(EvalExampleVersion.id.desc())
        .all()
    )
    kept: list[EvalExampleVersion] = []
    for row in rows:
        if kept and _content_from_snapshot(row.snapshot or {}) == _content_from_snapshot(
            kept[-1].snapshot or {}
        ):
            continue
        kept.append(row)
    return {
        "versions": [
            {
                "id": row.id,
                "version": row.version,
                "note": row.note or "",
                "snapshot": row.snapshot or {},
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in kept
        ]
    }


@router.post("/examples/{example_id}/rollback")
def rollback_example(
    example_id: str,
    version: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """回滚到某个历史版本：把那一版的内容写成新的一版，历史不丢。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    target = (
        db.query(EvalExampleVersion)
        .filter(
            EvalExampleVersion.example_id == example_id,
            EvalExampleVersion.version == version,
        )
        .order_by(EvalExampleVersion.id.desc())
        .first()
    )
    if target is None:
        raise HTTPException(status_code=404, detail=f"找不到版本 {version}")

    snapshot = target.snapshot or {}
    row.name = str(snapshot.get("name") or row.name)
    row.goal = str(snapshot.get("goal") or "")
    # 旧版本快照没有 dataset_id：保留当前的家，别让回滚把用例搬走。
    if snapshot.get("dataset_id"):
        row.dataset_id = str(snapshot.get("dataset_id"))
    row.difficulty = str(snapshot.get("difficulty") or "")
    row.risk = str(snapshot.get("risk") or "")
    row.source = str(snapshot.get("source") or "")
    row.source_session_id = str(snapshot.get("source_session_id") or "")
    row.creator = str(snapshot.get("creator") or "")
    row.input_payload = dict(snapshot.get("input_payload") or {})
    row.expected_output = dict(snapshot.get("expected_output") or {})
    # 旧版本快照没有 few_shot 字段：保留当前的，别让回滚清掉攒出来的示例。
    if "few_shot" in snapshot:
        row.few_shot = _validate_few_shot(snapshot.get("few_shot") or [])

    old_version = row.version or "v1.0"
    row.prev_version = f"上一版 {old_version}"
    row.version = _next_version(old_version)
    db.flush()
    _record_version(db, row, f"回滚到 {version}")
    _bump_dataset_revision(db, row.dataset_id)
    db.commit()
    db.refresh(row)
    return {"example": _example_out(row, _dataset_name_map(db))}


@router.get("/tools")
def list_tools(
    _user: User = Depends(require_roles("supervisor")),
):
    """能力约束可选的能力清单（技能 + 工具），以及级别取值。"""
    return {
        "capabilities": [dict(item) for item in CAPABILITIES],
        "tools": list(TOOL_NAMES),
        "levels": list(LEVELS),
    }
