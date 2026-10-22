from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import ModelSettingsIn, ModelSettingsOut, ModelTestResponse
from ..security import require_roles
from ..services.settings import save_model_config, settings_out, test_model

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
