"""按节点 LLM 参数：默认值在代码，覆盖值在 ``llm_node_configs``，变更写审计。

新主链的 LLM 节点只有 ``safety / route / think / respond``；旧 ``planner`` 与
``output_guard`` 的配置行保留在库里但不再读取。``complete_for`` 是节点拿模型的
唯一入口；停用节点抛 ``NodeDisabled``，各节点走自己的确定性回退。
"""

from __future__ import annotations

from contextvars import ContextVar

from sqlalchemy.orm import Session

from ..llm import chat_completion

# 评测运行可临时覆盖节点参数；只影响当前执行线程，不改全局配置（模型覆盖走 services.settings）。
_current: ContextVar[dict | None] = ContextVar("llm_run_override", default=None)
RUN_OVERRIDE_FIELDS = ("temperature", "max_tokens", "timeout_s")


def set_run_override(overrides: dict | None) -> None:
    _current.set(
        {
            key: value
            for key, value in (overrides or {}).items()
            if key in RUN_OVERRIDE_FIELDS and value is not None
        }
        or None
    )


def get_run_override() -> dict:
    return dict(_current.get() or {})


def clear_run_override() -> None:
    _current.set(None)


NODE_DEFAULTS: dict[str, dict] = {
    "safety": {"temperature": 0.0, "max_tokens": 800, "timeout_s": 10},
    "route": {"temperature": 0.0, "max_tokens": 800, "timeout_s": 30},
    "think": {"temperature": 0.0, "max_tokens": 8192, "timeout_s": 180},
    "respond": {"temperature": 0.4, "max_tokens": 4096, "timeout_s": 120},
}

NODE_IDS: tuple[str, ...] = tuple(NODE_DEFAULTS)

FIELD_RANGES: dict[str, tuple[float, float]] = {
    "temperature": (0.0, 2.0),
    "max_tokens": (64, 8192),
    "timeout_s": (5, 300),
}


class NodeDisabled(RuntimeError):
    """节点被主管停用；各节点走自己的确定性回退。"""


def get_node_config(db: Session, node_id: str) -> dict:
    """返回节点的生效参数（默认值 + 表内覆盖值）。"""
    from ...models import LLMNodeConfig

    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    default = NODE_DEFAULTS[node_id]
    row = db.get(LLMNodeConfig, node_id)
    config = {"node_id": node_id, "model": None, "enabled": True, **default}
    if row is not None:
        if row.model:
            config["model"] = row.model
        for field in ("temperature", "max_tokens", "timeout_s"):
            value = getattr(row, field)
            if value is not None:
                config[field] = value
        if row.enabled is not None:
            config["enabled"] = bool(row.enabled)
    return config


def list_node_configs(db: Session) -> list[dict]:
    items = []
    for node_id in NODE_IDS:
        config = get_node_config(db, node_id)
        items.append({**config, "defaults": dict(NODE_DEFAULTS[node_id])})
    return items


def validate_node_values(node_id: str, values: dict) -> dict:
    """校验并清洗写入值；非法值抛 ValueError，未知节点抛 KeyError。"""
    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    cleaned: dict = {}
    for field in ("temperature", "max_tokens", "timeout_s"):
        value = values.get(field)
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} 必须是数字") from exc
        low, high = FIELD_RANGES[field]
        if not low <= number <= high:
            raise ValueError(f"{field} 必须在 {low} 到 {high} 之间")
        cleaned[field] = number if field == "temperature" else int(number)
    if "enabled" in values and values["enabled"] is not None:
        if not isinstance(values["enabled"], bool):
            raise ValueError("enabled 必须是布尔值")
        cleaned["enabled"] = values["enabled"]
    if "model" in values:
        model = (values.get("model") or "").strip()
        if len(model) > 100:
            raise ValueError("model 不能超过 100 个字符")
        cleaned["model"] = model or None
    return cleaned


def save_node_config(db: Session, node_id: str, values: dict, user=None) -> dict:
    """保存覆盖值并写 before/after 审计；返回保存后的生效参数。"""
    from ...models import LLMNodeConfig, LLMNodeConfigEvent

    cleaned = validate_node_values(node_id, values)
    before = get_node_config(db, node_id)
    row = db.get(LLMNodeConfig, node_id)
    if row is None:
        row = LLMNodeConfig(node_id=node_id)
        db.add(row)
    for field, value in cleaned.items():
        setattr(row, field, value)
    row.updated_by_id = getattr(user, "id", None)
    db.flush()
    after = get_node_config(db, node_id)
    db.add(
        LLMNodeConfigEvent(
            node_id=node_id,
            actor_id=getattr(user, "id", None),
            before=before,
            after=after,
        )
    )
    db.flush()
    return {**after, "defaults": dict(NODE_DEFAULTS[node_id])}


def complete_for(db: Session, messages: list[dict], *, node_id: str, **kwargs):
    """节点级模型入口：读配置并调用 chat_completion；停用节点抛 NodeDisabled。

    参数优先序：调用方显式传入 > 运行期覆盖（评测）> 节点配置/默认值。
    模型覆盖走 ``services.settings.set_model_override``，这里不读。
    """
    config = get_node_config(db, node_id)
    if not config["enabled"]:
        raise NodeDisabled(f"节点 {node_id} 已停用")
    override = _current.get() or {}
    kwargs.setdefault("temperature", override.get("temperature", config["temperature"]))
    kwargs.setdefault("max_tokens", override.get("max_tokens", config["max_tokens"]))
    kwargs.setdefault("timeout", override.get("timeout_s", config["timeout_s"]))
    kwargs.setdefault("model", config["model"])
    return chat_completion(db, messages, **kwargs)
