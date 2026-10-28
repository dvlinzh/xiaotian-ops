"""演示器 API：场景目录、重置、逐步执行与状态查询。

演示入口在顾客会话端，只操作 ``S-demo-run-`` 前缀的演示会话；不读写真实顾客会话。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..demo import runner

router = APIRouter(prefix="/api/demo", tags=["demo"])


class StepRequest(BaseModel):
    session_id: str
    index: int


@router.get("/scenarios")
def list_scenarios():
    return {"scenarios": runner.list_scenarios()}


@router.post("/scenarios/{scenario_id}/reset")
def reset_scenario(
    scenario_id: str,
    db: Session = Depends(get_db),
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
):
    try:
        return runner.demo_state(db, scenario_id, session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
