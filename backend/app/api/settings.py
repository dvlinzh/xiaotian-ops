from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import (
    BehaviorSettingsIn,
    BehaviorSettingsOut,
    ModelSettingsIn,
    ModelSettingsOut,
    ModelTestResponse,
)
from ..security import require_roles
from ..services.settings import (
    get_behavior_config,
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
