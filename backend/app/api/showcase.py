"""演示器 API：场景目录、重置、逐步执行与状态查询。

演示入口在顾客会话端，只操作 ``S-showcase-run-`` 前缀的演示会话；不读写真实顾客会话。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..showcase import recordings, runner
from ..models import User
from ..security import get_current_user

router = APIRouter(prefix="/api/showcase", tags=["showcase"])


class StepRequest(BaseModel):
    session_id: str
    index: int


@router.get("/scenarios")
def list_scenarios(_user: User = Depends(get_current_user)):
    return {"scenarios": runner.list_scenarios()}


@router.get("/scenarios/{scenario_id}/recording")
def scenario_recording(
    scenario_id: str,
    _user: User = Depends(get_current_user),
):
    """预录回放：不调用模型，只返回正式跑那一遍的回复、断言和真实耗时。"""
    try:
        return recordings.payload(scenario_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/reset")
def reset_scenario(
    scenario_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return runner.reset_run(db, scenario_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/step")
def run_step(
    scenario_id: str,
    payload: StepRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return runner.run_step(db, scenario_id, payload.session_id, payload.index)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/state")
def scenario_state(
    scenario_id: str,
    session_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        return runner.showcase_state(db, scenario_id, session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
