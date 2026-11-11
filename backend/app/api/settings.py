from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agent.core import llm_config
from ..db import get_db
from ..models import LLMNodePrompt, User
from ..schemas import (
    BehaviorSettingsIn,
    BehaviorSettingsOut,
    LLMNodeConfigIn,
    LLMNodeConfigOut,
    ModelSettingsIn,
    ModelSettingsOut,
    ModelTestResponse,
)
from ..security import require_roles
from ..services.settings import (
    get_behavior_config,
    get_model_config,
    save_behavior_config,
    save_model_config,
    settings_out,
    test_model,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/model", response_model=ModelSettingsOut)
def get_model_settings(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    return ModelSettingsOut(**settings_out(db))


@router.put("/model", response_model=ModelSettingsOut)
def put_model_settings(
    payload: ModelSettingsIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    save_model_config(db, payload, user)
    return ModelSettingsOut(**settings_out(db))


@router.post("/model/test", response_model=ModelTestResponse)
def test_model_settings(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    return ModelTestResponse(**test_model(db))


@router.get("/behavior", response_model=BehaviorSettingsOut)
def get_behavior_settings(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    return BehaviorSettingsOut(**get_behavior_config(db))


@router.put("/behavior", response_model=BehaviorSettingsOut)
def put_behavior_settings(
    payload: BehaviorSettingsIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    save_behavior_config(db, payload, user)
    return BehaviorSettingsOut(**get_behavior_config(db))


# --- 按节点 LLM 配置（仅主管；不含 API Key） ---


def _node_out(item: dict, global_model: str) -> LLMNodeConfigOut:
    return LLMNodeConfigOut(**item, global_model=global_model)


@router.get("/llm-nodes", response_model=list[LLMNodeConfigOut])
def list_llm_node_configs(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    global_model = get_model_config(db)["model"]
    return [_node_out(item, global_model) for item in llm_config.list_node_configs(db)]


@router.put("/llm-nodes/{node_id}", response_model=LLMNodeConfigOut)
def put_llm_node_config(
    node_id: str,
    payload: LLMNodeConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    values = payload.model_dump(exclude_none=True)
    try:
        item = llm_config.save_node_config(db, node_id, values, user)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return _node_out(item, get_model_config(db)["model"])


# --- 按节点提示词版本（仅主管；DB 化只覆盖 safety/route/think/respond 四个节点） ---


class LLMNodePromptIn(BaseModel):
    version: str = ""
    body: str = ""


class LLMNodePromptOut(BaseModel):
    node_id: str
    version: str
    body: str
    is_current: bool
    created_by: str
    created_at: datetime


class LLMNodePromptListOut(BaseModel):
    node_id: str
    current_version: str
    prompts: list[LLMNodePromptOut]


class LLMNodePromptEnvelopeOut(BaseModel):
    prompt: LLMNodePromptOut


PROMPT_VERSION_MAX_LENGTH = 50


def _ensure_prompt_node(node_id: str) -> None:
    if node_id not in llm_config.NODE_IDS:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")


def _prompt_out(row: LLMNodePrompt) -> LLMNodePromptOut:
    return LLMNodePromptOut(
        node_id=row.node_id,
        version=row.version,
        body=row.body,
        is_current=bool(row.is_current),
        created_by=row.created_by or "",
        created_at=row.created_at,
    )


def _clean_prompt_payload(payload: LLMNodePromptIn) -> tuple[str, str]:
    version = (payload.version or "").strip()
    if not version or len(version) > PROMPT_VERSION_MAX_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"version 必填且不超过 {PROMPT_VERSION_MAX_LENGTH} 个字符",
        )
    body = (payload.body or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="body 不能为空")
    return version, body


class LLMNodePromptListOut(BaseModel):
    """某节点的提示词版本列表：带当前生效版本，前端配置页直接用。"""

    node_id: str
    current_version: str = ""
    prompts: list[LLMNodePromptOut]


@router.get("/llm-nodes/{node_id}/prompts", response_model=LLMNodePromptListOut)
def list_llm_node_prompts(
    node_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    _ensure_prompt_node(node_id)
    rows = (
        db.query(LLMNodePrompt)
        .filter(LLMNodePrompt.node_id == node_id)
        .order_by(LLMNodePrompt.id.desc())
        .all()
    )
    items = [_prompt_out(row) for row in rows]
    current_version = next((item.version for item in items if item.is_current), "")
    return LLMNodePromptListOut(
        node_id=node_id, current_version=current_version, prompts=items
    )


@router.post("/llm-nodes/{node_id}/prompts", response_model=LLMNodePromptOut)
def create_llm_node_prompt(
    node_id: str,
    payload: LLMNodePromptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    _ensure_prompt_node(node_id)
    version, body = _clean_prompt_payload(payload)
    exists = (
        db.query(LLMNodePrompt)
        .filter(
            LLMNodePrompt.node_id == node_id,
            LLMNodePrompt.version == version,
        )
        .first()
    )
    if exists is not None:
        raise HTTPException(status_code=409, detail=f"版本已存在：{version}")
    row = LLMNodePrompt(
        node_id=node_id,
        version=version,
        body=body,
        is_current=False,
        created_by=(user.name or "")[:60],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _prompt_out(row)


@router.post("/llm-nodes/{node_id}/prompts/{version}/activate", response_model=LLMNodePromptOut)
def activate_llm_node_prompt(
    node_id: str,
    version: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    _ensure_prompt_node(node_id)
    row = (
        db.query(LLMNodePrompt)
        .filter(
            LLMNodePrompt.node_id == node_id,
            LLMNodePrompt.version == version,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail=f"版本不存在：{version}")
    # 激活与旧版本下线放在同一事务里，保证每个节点最多一条 is_current。
    others = (
        db.query(LLMNodePrompt)
        .filter(
            LLMNodePrompt.node_id == node_id,
            LLMNodePrompt.is_current.is_(True),
            LLMNodePrompt.id != row.id,
        )
        .all()
    )
    for other in others:
        other.is_current = False
    row.is_current = True
    db.commit()
    db.refresh(row)
    return _prompt_out(row)
