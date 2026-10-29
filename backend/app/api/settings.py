from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..agent.loop import llm_config
from ..db import get_db
from ..models import User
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
