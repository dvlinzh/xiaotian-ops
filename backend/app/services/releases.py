"""发布快照：把运行时可改的配置存一份，回滚时按它还原。

快照覆盖的是「存在库里、主管能在后台改」的配置：

- ``app_settings``：模型与行为参数、会话规则阈值；
- ``llm_node_configs``：各 LLM 节点的覆盖值（表里存什么就存什么，代码默认值不归它管）。

不在快照里：

- API Key：密钥不进快照，回滚也不动它；
- 提示词与工具开关：它们在代码里，改它们要发版；
- 业务数据：订单、工单、规则文本都不动。

回滚前先给当前状态自动存一份，这样回滚本身也能再回滚。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..agent.core import llm_config
from ..models import (
    AppSetting,
    LLMNodeConfig,
    LLMNodeConfigEvent,
    ReleaseSnapshot,
    User,
)
from .settings import get_setting, set_setting

# 所有能在后台改的配置项；密钥单独排除，快照与回滚都不碰它。
CONFIG_SETTING_KEYS = (
    "llm_provider",
    "llm_base_url",
    "llm_model",
    "llm_temperature",
    "max_tasks_per_turn",
    "max_reply_chars",
    "conversation_rules",
    "llm_api_key_encrypted",
)
EXCLUDED_SETTING_KEYS = ("llm_api_key_encrypted",)
# 进快照的配置项（白名单）：回滚只动这些键。
SNAPSHOT_SETTING_KEYS = tuple(
    key for key in CONFIG_SETTING_KEYS if key not in EXCLUDED_SETTING_KEYS
)

NODE_FIELDS = ("model", "temperature", "max_tokens", "timeout_s", "enabled")


def _node_override(row: LLMNodeConfig | None) -> dict:
    """节点表里的覆盖值；没有行就是空（表示用代码默认值）。"""
    if row is None:
        return {}
    return {field: getattr(row, field) for field in NODE_FIELDS}


def _next_version(db: Session) -> str:
    """版本号 v1、v2…按已有的最大版本号递增（按条数算会在删过快照后重号）。"""
    numbers = []
    for row in db.query(ReleaseSnapshot.version).all():
        try:
            numbers.append(int(str(row[0]).lstrip("v")))
        except (TypeError, ValueError):
            continue
    return f"v{max(numbers) + 1 if numbers else 1}"


def current_content(db: Session) -> dict:
    """当前生效的运行时配置。"""
    settings_map: dict[str, str] = {}
    for key in SNAPSHOT_SETTING_KEYS:
        value = get_setting(db, key)
        if value is not None:
            settings_map[key] = value
    # 只收当前主链在用的节点；旧主链遗留的行运行时根本不读，收进来回滚也认不了。
    nodes = {}
    for node_id in llm_config.NODE_IDS:
        override = _node_override(db.get(LLMNodeConfig, node_id))
        if override:
            nodes[node_id] = override
    return {"app_settings": settings_map, "llm_nodes": nodes}


def capture(
    db: Session,
    *,
    name: str = "",
    note: str = "",
    user: User | None = None,
    rollback_of: int | None = None,
) -> ReleaseSnapshot:
    """存一份当前配置快照（不提交，由调用方决定）。"""
    snapshot = ReleaseSnapshot(
        version=_next_version(db),
        name=name.strip(),
        note=note.strip(),
        content=current_content(db),
        rollback_of=rollback_of,
        created_by_id=getattr(user, "id", None),
        created_by_name=getattr(user, "name", "") or "",
    )
    db.add(snapshot)
    db.flush()
    return snapshot


def restore(db: Session, snapshot: ReleaseSnapshot, user: User | None = None) -> dict:
    """按快照还原配置，返回这次改了什么。"""
    safety = capture(
        db,
        name=f"回滚前自动存档（{snapshot.version}）",
        note=f"回滚到 {snapshot.version} 之前的状态",
        user=user,
        rollback_of=snapshot.id,
    )

    content = snapshot.content or {}
    settings_map = content.get("app_settings") or {}
    changed_settings: list[str] = []
    for key in SNAPSHOT_SETTING_KEYS:
        value = settings_map.get(key)
        row = db.get(AppSetting, key)
        if value is None:
            # 快照里没有这个键 = 当时用的是默认值，回滚要把覆盖值删掉。
            if row is not None:
                db.delete(row)
                changed_settings.append(key)
            continue
        if row is None or row.value != value:
            set_setting(db, key, value, user)
            changed_settings.append(key)

    nodes = content.get("llm_nodes") or {}
    changed_nodes: list[str] = []
    for node_id in llm_config.NODE_IDS:
        values = nodes.get(node_id)
        if values is None:
            values = {}
        row = db.get(LLMNodeConfig, node_id)
        current = _node_override(row)
        if current == values:
            continue
        before = llm_config.get_node_config(db, node_id)
        if values and any(value is not None for value in values.values()):
            if row is None:
                row = LLMNodeConfig(node_id=node_id)
                db.add(row)
            for field, value in values.items():
                setattr(row, field, value)
            row.updated_by_id = getattr(user, "id", None)
            db.flush()
        elif row is not None:
            db.delete(row)
            db.flush()
        db.add(
            LLMNodeConfigEvent(
                node_id=node_id,
                actor_id=getattr(user, "id", None),
                before=before,
                after=llm_config.get_node_config(db, node_id),
            )
        )
        db.flush()
        changed_nodes.append(node_id)

    db.commit()
    return {
        "restored_from": snapshot.version,
        "safety_snapshot_id": safety.id,
        "changed_settings": changed_settings,
        "changed_nodes": changed_nodes,
    }
