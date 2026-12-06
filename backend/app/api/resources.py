"""开发者后台 · 资源与工具：技能分册与工具说明的读取、草稿、发布。

身份（有哪些工具、读写属性、技能用哪些工具）来自代码，这里只维护可编辑部分：
工具说明 / 参数说明 / 启用开关，以及技能的流程提示词。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import SkillDefinition, User
from ..security import require_roles
from ..services import resources as resource_service

router = APIRouter(prefix="/api/admin/resources", tags=["resources"])

# 读写都限主管：资源改动会直接影响模型行为。
CanEdit = Depends(require_roles("supervisor"))


class SkillDraftIn(BaseModel):
    body: str = ""


class SkillStateOut(BaseModel):
    id: str
    prompt_body: str
    draft_body: str
    has_draft: bool
    version: int
    published_by: str = ""
    published_at: str | None = None


class ToolUpdateIn(BaseModel):
    description: str | None = None
    params: list[dict] | None = None
    enabled: bool | None = None


class ToolOut(BaseModel):
    name: str
    label: str
    description: str
    params: list[dict] = Field(default_factory=list)
    access: str
    enabled: bool
    version: int
    used_by: list[str] = Field(default_factory=list)
    orphan: bool = False
    updated_by: str = ""
    updated_at: str | None = None


class ResourcesOut(BaseModel):
    skills: list[dict]
    tools: list[dict]
    state: dict
    synced: dict


def _skill_state(db: Session, skill_id: str) -> SkillStateOut:
    row = db.get(SkillDefinition, skill_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    return SkillStateOut(
        id=row.id,
        prompt_body=row.prompt_body,
        draft_body=row.draft_body,
        has_draft=bool(row.draft_body and row.draft_body != row.prompt_body),
        version=row.version,
        published_by=row.published_by,
        published_at=row.published_at.isoformat() if row.published_at else None,
    )


def _tool_out(db: Session, name: str) -> ToolOut:
    row = resource_service.tool_row(db, name)
    if row is None:
        raise HTTPException(status_code=404, detail="工具不存在")
    return ToolOut(**row)


@router.get("", response_model=ResourcesOut)
def get_resources(db: Session = Depends(get_db), user: User = CanEdit):
    """一次返回技能、工具与提示词生效状态；顺带补齐代码里新增的工具。"""
    synced = resource_service.sync_resources(db)
    db.commit()
    return {
        "skills": resource_service.skill_rows(db),
        "tools": resource_service.tool_rows(db),
        "state": resource_service.prompt_state(db),
        "synced": synced,
    }


@router.put("/skills/{skill_id}/draft", response_model=SkillStateOut)
def save_skill_draft(
    skill_id: str,
    payload: SkillDraftIn,
    db: Session = Depends(get_db),
    user: User = CanEdit,
):
    """存草稿：不影响线上正在用的分册。"""
    body = (payload.body or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="分册正文不能为空")
    row = resource_service.save_skill_draft(db, skill_id, body, user.name or user.username)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    db.commit()
    return _skill_state(db, skill_id)


@router.post("/skills/{skill_id}/publish", response_model=SkillStateOut)
def publish_skill(
    skill_id: str,
    db: Session = Depends(get_db),
    user: User = CanEdit,
):
    """发布草稿：正文落地、版本 +1、清空草稿。"""
    row = resource_service.publish_skill(db, skill_id, user.name or user.username)
    if row is None:
        raise HTTPException(status_code=400, detail="没有可发布的草稿")
    db.commit()
    return _skill_state(db, skill_id)


@router.delete("/skills/{skill_id}/draft", response_model=SkillStateOut)
def discard_skill_draft(
    skill_id: str,
    db: Session = Depends(get_db),
    user: User = CanEdit,
):
    """丢弃草稿，回到线上版本。"""
    if not resource_service.discard_skill_draft(db, skill_id):
        raise HTTPException(status_code=400, detail="没有草稿")
    db.commit()
    return _skill_state(db, skill_id)


@router.put("/tools/{name}", response_model=ToolOut)
def update_tool(
    name: str,
    payload: ToolUpdateIn,
    db: Session = Depends(get_db),
    user: User = CanEdit,
):
    """改工具说明 / 参数说明 / 启用开关；工具名与读写属性不可改。"""
    row = resource_service.update_tool(
        db,
        name,
        description=payload.description,
        params=payload.params,
        enabled=payload.enabled,
        user=user.name or user.username,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="工具不存在")
    db.commit()
    return _tool_out(db, name)
