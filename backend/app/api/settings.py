from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agent.core import llm_config
from ..agent.core import prompts as core_prompts
from ..db import get_db
from ..models import LLMNodePrompt, LLMNodePromptDraft, User, utcnow
from ..schemas import (
    BehaviorSettingsIn,
    BehaviorSettingsOut,
    LLMNodeConfigDraftOut,
    LLMNodeConfigIn,
    LLMNodeConfigOut,
    ModelProviderIn,
    ModelProviderOut,
    ModelSettingsIn,
    ModelSettingsOut,
    ModelTestIn,
    ModelTestResponse,
)
from ..security import require_roles, get_current_user
from ..services import model_profiles
from ..services.settings import (
    get_behavior_config,
    get_judge_model,
    get_model_config,
    save_behavior_config,
    save_judge_model,
    save_model_config,
    settings_out,
    test_model,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


class JudgeModelSettingsIn(BaseModel):
    model: str = ""
    model_profile_id: int | None = None


class JudgeModelSettingsOut(BaseModel):
    model: str
    model_profile_id: int | None = None
    model_profile_name: str = ""
    global_model: str
    effective_model: str
    inherited: bool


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


# --- 模型提供商 + 模型目录：运营侧维护，节点从模型目录里选并复制快照 ---


@router.get("/model-provider-presets")
def list_model_provider_presets(
    user: User = Depends(require_roles("supervisor")),
):
    return model_profiles.list_presets()


@router.get("/model-providers", response_model=list[ModelProviderOut])
def list_model_providers(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    return [ModelProviderOut(**item) for item in model_profiles.list_providers(db)]


@router.post("/model-providers", response_model=ModelProviderOut)
def create_model_provider(
    payload: ModelProviderIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        row = model_profiles.create_provider(
            db, payload.model_dump(exclude_unset=True), user
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(row)
    return ModelProviderOut(**model_profiles.provider_out(db, row))


@router.put("/model-providers/{provider_id}", response_model=ModelProviderOut)
def update_model_provider(
    provider_id: int,
    payload: ModelProviderIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        row = model_profiles.update_provider(
            db, provider_id, payload.model_dump(exclude_unset=True), user
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="模型提供商不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    db.refresh(row)
    return ModelProviderOut(**model_profiles.provider_out(db, row))


@router.delete("/model-providers/{provider_id}")
def delete_model_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        model_profiles.delete_provider(db, provider_id, user)
    except KeyError:
        raise HTTPException(status_code=404, detail="模型提供商不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return {"ok": True}


@router.post("/model-providers/{provider_id}/test", response_model=ModelTestResponse)
def test_model_provider(
    provider_id: int,
    payload: ModelTestIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    from ..agent.llm import chat_completion
    from ..models import ModelProfile

    try:
        provider = model_profiles.get_provider(db, provider_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="模型提供商不存在")
    query = db.query(ModelProfile).filter(ModelProfile.provider_id == provider.id)
    if payload.profile_id is not None:
        query = query.filter(ModelProfile.id == payload.profile_id)
    entry = query.order_by(ModelProfile.sort_order.asc(), ModelProfile.id.asc()).first()
    if entry is None:
        return ModelTestResponse(ok=False, message="先给这个提供商添加一个模型")
    runtime = model_profiles.provider_runtime(db, provider)
    if not runtime["api_key"]:
        return ModelTestResponse(ok=False, message="这个提供商和全局都没有 API Key")
    try:
        reply = chat_completion(
            db,
            [
                {"role": "system", "content": "你是连接测试助手，只回复 OK。"},
                {"role": "user", "content": "请回复 OK"},
            ],
            temperature=0,
            max_tokens=32,
            timeout=20,
            model=entry.model,
            protocol=runtime["protocol"],
            provider=runtime["vendor"],
            base_url=runtime["base_url"],
            api_key=runtime["api_key"],
            reasoning_effort=entry.reasoning_effort,
        )
        return ModelTestResponse(ok=True, message=f"连接成功：{(reply or '')[:80]}")
    except Exception as exc:  # noqa: BLE001 - 原样给页面展示
        return ModelTestResponse(
            ok=False, message=f"连接失败：{exc.__class__.__name__}: {exc}"
        )


@router.get("/judge-model", response_model=JudgeModelSettingsOut)
def get_judge_model_settings(
    db: Session = Depends(get_db), _user: User = Depends(get_current_user)
):
    return JudgeModelSettingsOut(**get_judge_model(db))


@router.put("/judge-model", response_model=JudgeModelSettingsOut)
def put_judge_model_settings(
    payload: JudgeModelSettingsIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    return JudgeModelSettingsOut(
        **save_judge_model(
            db,
            payload.model,
            user,
            payload.model_profile_id,
        )
    )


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


# --- 节点参数草稿：改它不影响线上，发布管理统一上线（仅主管） ---


@router.get("/llm-node-config-drafts", response_model=list[LLMNodeConfigDraftOut])
def list_llm_node_config_drafts(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    return [LLMNodeConfigDraftOut(**item) for item in llm_config.list_node_drafts(db)]


@router.put(
    "/llm-node-config-drafts/{node_id}", response_model=LLMNodeConfigDraftOut
)
def put_llm_node_config_draft(
    node_id: str,
    payload: LLMNodeConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    values = payload.model_dump(exclude_unset=True)
    try:
        item = llm_config.save_node_draft(db, node_id, values, user)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return LLMNodeConfigDraftOut(**item)


class LLMNodeConfigVersionOut(BaseModel):
    id: int
    node_id: str
    version: str = ""
    label: str = ""
    model: str = ""
    model_profile_id: int | None = None
    model_snapshot: dict | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_s: int | None = None
    created_by: str = ""
    created_at: datetime | None = None


class LLMNodeConfigVersionListOut(BaseModel):
    node_id: str
    versions: list[LLMNodeConfigVersionOut]


@router.get(
    "/llm-nodes/{node_id}/config-versions",
    response_model=LLMNodeConfigVersionListOut,
)
def list_llm_node_config_versions(
    node_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        items = llm_config.list_node_config_versions(db, node_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")
    return LLMNodeConfigVersionListOut(node_id=node_id, versions=items)


@router.post(
    "/llm-nodes/{node_id}/config-versions/{version_id}/draft",
    response_model=LLMNodeConfigDraftOut,
)
def save_llm_node_config_version_as_draft(
    node_id: str,
    version_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """把一条历史版本原样存成草稿；线上配置不受影响。"""
    try:
        item = llm_config.save_node_draft_from_version(
            db, node_id, version_id, user
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return LLMNodeConfigDraftOut(**item)


# --- 按节点提示词：线上版本 / 单份草稿 / 发布（仅主管） ---


class LLMNodePromptIn(BaseModel):
    version: str = ""
    body: str = ""


class LLMNodePromptDraftIn(BaseModel):
    body: str = ""
    # 从哪一版改出来的；不传时按当前线上版本记，便于发布时对照。
    base_version: str = ""


class LLMNodePromptPublishIn(BaseModel):
    version: str = ""


class LLMNodePromptOut(BaseModel):
    node_id: str
    version: str
    body: str
    is_current: bool
    # online 线上 / archived 历史（草稿单独存在 llm_node_prompt_drafts）
    status: str = "archived"
    published_at: datetime | None = None
    published_by: str = ""
    created_by: str
    created_at: datetime


class LLMNodePromptDraftOut(BaseModel):
    node_id: str
    body: str
    base_version: str = ""
    updated_by: str = ""
    updated_at: datetime | None = None


class LLMNodePromptOnlineOut(BaseModel):
    version: str
    body: str
    # db = 库里发布过的版本；code = 还没发布过，运行时用代码基线
    source: str
    published_at: datetime | None = None
    published_by: str = ""


class LLMNodePromptListOut(BaseModel):
    """某节点的提示词工作区：线上版本（含代码基线）+ 唯一草稿 + 历史版本。"""

    node_id: str
    current_version: str = ""
    online: LLMNodePromptOnlineOut
    draft: LLMNodePromptDraftOut | None = None
    prompts: list[LLMNodePromptOut]


class LLMNodePromptEnvelopeOut(BaseModel):
    prompt: LLMNodePromptOut


class LLMNodePromptDraftEnvelopeOut(BaseModel):
    draft: LLMNodePromptDraftOut | None = None


PROMPT_VERSION_MAX_LENGTH = 50
PROMPT_BODY_MAX_LENGTH = 60000


def _ensure_prompt_node(node_id: str) -> None:
    if node_id not in llm_config.NODE_IDS:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")


def _prompt_out(row: LLMNodePrompt) -> LLMNodePromptOut:
    current = bool(row.is_current)
    status = row.status or ("online" if current else "archived")
    return LLMNodePromptOut(
        node_id=row.node_id,
        version=row.version,
        body=row.body,
        is_current=current,
        status=status,
        published_at=row.published_at or (row.created_at if current else None),
        published_by=(row.published_by or (row.created_by if current else "")) or "",
        created_by=row.created_by or "",
        created_at=row.created_at,
    )


def _draft_out(row: LLMNodePromptDraft | None) -> LLMNodePromptDraftOut | None:
    if row is None:
        return None
    return LLMNodePromptDraftOut(
        node_id=row.node_id,
        body=row.body or "",
        base_version=row.base_version or "",
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


def _online_out(db: Session, node_id: str) -> LLMNodePromptOnlineOut:
    """线上实际生效的正文：有 DB 当前版本用 DB，否则回落代码基线。"""
    row = (
        db.query(LLMNodePrompt)
        .filter(
            LLMNodePrompt.node_id == node_id,
            LLMNodePrompt.is_current.is_(True),
        )
        .first()
    )
    if row is not None:
        return LLMNodePromptOnlineOut(
            version=row.version,
            body=row.body,
            source="db",
            published_at=row.published_at or row.created_at,
            published_by=(row.published_by or row.created_by or ""),
        )
    body, version = core_prompts.get_system_prompt(db, node_id)
    return LLMNodePromptOnlineOut(
        version=version,
        body=body,
        source="code",
        published_at=None,
        published_by="",
    )


def _clean_prompt_body(raw: str) -> str:
    body = (raw or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="提示词正文不能为空")
    if len(body) > PROMPT_BODY_MAX_LENGTH:
        raise HTTPException(
            status_code=400, detail=f"提示词正文不能超过 {PROMPT_BODY_MAX_LENGTH} 字"
        )
    return body


def _clean_prompt_version(raw: str) -> str:
    version = (raw or "").strip()
    if not version or len(version) > PROMPT_VERSION_MAX_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"version 必填且不超过 {PROMPT_VERSION_MAX_LENGTH} 个字符",
        )
    return version


def _clean_prompt_payload(payload: LLMNodePromptIn) -> tuple[str, str]:
    version = _clean_prompt_version(payload.version)
    body = _clean_prompt_body(payload.body)
    return version, body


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
        node_id=node_id,
        current_version=current_version,
        online=_online_out(db, node_id),
        draft=_draft_out(db.get(LLMNodePromptDraft, node_id)),
        prompts=items,
    )


@router.put(
    "/llm-nodes/{node_id}/prompt-draft",
    response_model=LLMNodePromptDraftEnvelopeOut,
)
def save_llm_node_prompt_draft(
    node_id: str,
    payload: LLMNodePromptDraftIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """保存唯一草稿；只写草稿表，线上版本不受影响。"""
    _ensure_prompt_node(node_id)
    body = _clean_prompt_body(payload.body)
    base_version = (payload.base_version or "").strip()[:PROMPT_VERSION_MAX_LENGTH]
    if not base_version:
        base_version = _online_out(db, node_id).version

    row = db.get(LLMNodePromptDraft, node_id)
    if row is None:
        row = LLMNodePromptDraft(node_id=node_id)
        db.add(row)
    row.body = body
    row.base_version = base_version
    row.updated_by = (user.name or "")[:60]
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return LLMNodePromptDraftEnvelopeOut(draft=_draft_out(row))


@router.delete(
    "/llm-nodes/{node_id}/prompt-draft",
    response_model=LLMNodePromptDraftEnvelopeOut,
)
def discard_llm_node_prompt_draft(
    node_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    _ensure_prompt_node(node_id)
    row = db.get(LLMNodePromptDraft, node_id)
    if row is not None:
        db.delete(row)
        db.commit()
    return LLMNodePromptDraftEnvelopeOut(draft=None)


@router.post("/llm-nodes/{node_id}/prompts", response_model=LLMNodePromptEnvelopeOut)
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
        status="archived",
        created_by=(user.name or "")[:60],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return LLMNodePromptEnvelopeOut(prompt=_prompt_out(row))
