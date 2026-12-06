"""预录演示对话：正式跑一遍后把回复、断言与真实耗时记下来，演示时只回放。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

RECORDINGS_PATH = Path(__file__).with_name("recordings.json")


def load_all() -> dict[str, dict[str, Any]]:
    if not RECORDINGS_PATH.exists():
        return {}
    try:
        data = json.loads(RECORDINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(scenario_id: str) -> dict[str, Any] | None:
    item = load_all().get(scenario_id)
    if not isinstance(item, dict):
        return None
    turns = item.get("turns")
    if not isinstance(turns, list) or not turns:
        return None
    return item


def payload(scenario_id: str) -> dict[str, Any]:
    """返回场景目录与录制结果；没有录制时抛 KeyError，由 API 转 404。"""
    from .runner import serialize_scenario
    from .scenarios import SCENARIOS

    scenario = SCENARIOS[scenario_id]
    recording = load(scenario_id)
    if recording is None:
        raise KeyError("这个场景还没有录制，请先跑录制脚本")
    return {"scenario": serialize_scenario(scenario), "recording": recording}


def save(scenario_id: str, recording: dict[str, Any]) -> None:
    data = load_all()
    data[scenario_id] = recording
    RECORDINGS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
