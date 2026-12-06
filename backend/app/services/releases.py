"""发布快照：把运行时配置存一份，回滚时按它还原。

快照覆盖：

- ``app_settings``：模型连接（只含会被发布覆盖的全局模型键）；
- ``llm_node_configs``：各 LLM 节点的完整覆盖值；
- ``prompts``：四个节点的提示词版本与正文；
- ``retrieval`` / ``chunk`` / ``chunk.index_version_id``：检索参数、切片方案、索引版本；
- ``tools`` / ``skills``：工具说明与启停、技能分册正文与版本。

不在快照里：

- 行为上限、会话规则：保存即全量生效，不随版本冻结；
- 知识库制度：内容更新频繁，留在知识库管理，发布管理不打包；
- API Key：密钥不进快照，回滚也不动它；
- 业务数据：订单、工单、规则文本都不动。

回滚前先给当前状态自动存一份，这样回滚本身也能再回滚。
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from ..agent.core import llm_config, prompts as core_prompts
from ..models import (
    AppSetting,
    LLMNodeConfig,
    LLMNodeConfigEvent,
    LLMNodePrompt,
    RagChunkVersion,
    RagIndexVersion,
    RagRetrievalVersion,
    ReleaseSnapshot,
    SkillDefinition,
    ToolDefinition,
    User,
    utcnow,
)
from ..rag import settings as rag_settings
from .settings import get_setting, set_setting

# 会随发布版本走的全局键；行为上限、会话规则保存即生效，不在这里。
CONFIG_SETTING_KEYS = (
    "llm_provider",
    "llm_base_url",
    "llm_model",
    "llm_temperature",
    "llm_context_window",
    "llm_reasoning_effort",
    "llm_api_key_encrypted",
)
EXCLUDED_SETTING_KEYS = ("llm_api_key_encrypted",)
# 进快照的配置项（白名单）：回滚只动这些键。
SNAPSHOT_SETTING_KEYS = tuple(
    key for key in CONFIG_SETTING_KEYS if key not in EXCLUDED_SETTING_KEYS
)

# 节点参数：用户确认要进快照的完整集合。top_k 明确不需要，enabled 取消（默认开启）。
NODE_FIELDS = (
    "model",
    "model_profile_id",
    "model_snapshot",
    "fallback",
    "context_window",
    "reasoning_effort",
    "temperature",
    "max_tokens",
    "timeout_s",
)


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


def bundle_hash(content: dict) -> str:
    raw = json.dumps(content or {}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _prompt_snapshot(db: Session) -> dict:
    out: dict[str, dict] = {}
    for node_id in core_prompts.CODE_PROMPTS:
        body, version = core_prompts.get_system_prompt(db, node_id)
        out[node_id] = {"version": version, "body": body}
    return out


def _retrieval_snapshot(db: Session) -> dict:
    versions = rag_settings.list_retrieval_versions(db)
    online_id = versions.get("online_id")
    row = db.get(RagRetrievalVersion, online_id) if online_id else None
    return {
        "version_id": online_id,
        "label": row.label if row else "",
        "params": rag_settings.retrieval_config(rag_settings.load(db)),
    }


def _chunk_snapshot(db: Session) -> dict:
    versions = rag_settings.list_chunk_versions(db)
    online_id = versions.get("online_id")
    row = db.get(RagChunkVersion, online_id) if online_id else None
    index_version = rag_settings.active_index_version(db)
    return {
        "version_id": online_id,
        "label": (row.note if row and row.note else f"切片 v{row.id}" if row else ""),
        "params": rag_settings.chunk_values(db),
        "index_version_id": index_version.id,
        "index_label": index_version.label or f"索引 v{index_version.id}",
    }


def current_content(db: Session) -> dict:
    """当前生效的完整运行时配置。"""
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
    return {
        "app_settings": settings_map,
        "llm_nodes": nodes,
        "prompts": _prompt_snapshot(db),
        "retrieval": _retrieval_snapshot(db),
        "chunk": _chunk_snapshot(db),
        "tools": _tool_snapshot(db),
        "skills": _skill_snapshot(db),
    }


def _tool_snapshot(db: Session) -> dict:
    """工具只冻结说明与启停：代码实现本身不随版本走。"""
    rows = db.query(ToolDefinition).order_by(ToolDefinition.name).all()
    return {
        row.name: {"description": row.description or "", "enabled": bool(row.enabled)}
        for row in rows
    }


def _skill_snapshot(db: Session) -> dict:
    """技能分册冻结正文与版本号；草稿不冻结，回滚不碰没发布的内容。"""
    rows = db.query(SkillDefinition).order_by(SkillDefinition.id).all()
    return {
        row.id: {"prompt_body": row.prompt_body or "", "version": row.version}
        for row in rows
    }


def _restore_resources(db: Session, content: dict) -> dict:
    """还原工具说明/启停与技能正文；快照里没有的条目不动，避免删掉后来新加的。"""
    changed_tools: list[str] = []
    for name, values in (content.get("tools") or {}).items():
        row = db.get(ToolDefinition, name)
        if row is None:
            continue
        description = values.get("description", "")
        enabled = bool(values.get("enabled", True))
        if (row.description or "") != description or bool(row.enabled) != enabled:
            row.description = description
            row.enabled = enabled
            row.version = (row.version or 0) + 1
            changed_tools.append(name)

    changed_skills: list[str] = []
    for skill_id, values in (content.get("skills") or {}).items():
        row = db.get(SkillDefinition, skill_id)
        if row is None:
            continue
        body = values.get("prompt_body", "")
        if not body or (row.prompt_body or "") == body:
            continue
        row.prompt_body = body
        row.version = (row.version or 0) + 1
        changed_skills.append(skill_id)

    return {"changed_tools": changed_tools, "changed_skills": changed_skills}


def capture(
    db: Session,
    *,
    name: str = "",
    note: str = "",
    user: User | None = None,
    rollback_of: int | None = None,
    content: dict | None = None,
    release_run_id: int | None = None,
    gate_result: dict | None = None,
    status: str = "active",
) -> ReleaseSnapshot:
    """存一份配置快照（不提交，由调用方决定）。"""
    payload = content if content is not None else current_content(db)
    snapshot = ReleaseSnapshot(
        version=_next_version(db),
        name=name.strip(),
        note=note.strip(),
        content=payload,
        rollback_of=rollback_of,
        release_run_id=release_run_id,
        gate_result=gate_result or {},
        bundle_hash=bundle_hash(payload),
        status=status,
        created_by_id=getattr(user, "id", None),
        created_by_name=getattr(user, "name", "") or "",
    )
    db.add(snapshot)
    db.flush()
    return snapshot


def _restore_prompts(
    db: Session, prompts: dict, user: User | None = None
) -> list[str]:
    changed: list[str] = []
    actor = ((user.name if user else "") or "")[:60]
    for node_id in core_prompts.CODE_PROMPTS:
        item = prompts.get(node_id) or {}
        version = str(item.get("version") or "").strip()
        body = str(item.get("body") or "").strip()
        rows = (
            db.query(LLMNodePrompt)
            .filter(LLMNodePrompt.node_id == node_id)
            .all()
        )
        target = next((row for row in rows if row.version == version), None)
        if target is None and version and body:
            target = LLMNodePrompt(
                node_id=node_id,
                version=version,
                body=body,
                is_current=False,
                status="archived",
                created_by=actor,
                published_by=actor,
            )
            db.add(target)
            db.flush()
        current = next((row for row in rows if row.is_current), None)
        if target is None:
            # 快照是代码常量：撤掉库里的当前版本，读取时自然回落代码基线。
            if current is not None:
                current.is_current = False
                current.status = "archived"
                changed.append(node_id)
            continue
        if current is not None and current.id != target.id:
            current.is_current = False
            current.status = "archived"
        if not target.is_current or target.status != "online":
            target.is_current = True
            target.status = "online"
            target.published_at = utcnow()
            if actor:
                target.published_by = actor
            changed.append(node_id)
    return changed


def _restore_retrieval(db: Session, payload: dict, user: User | None) -> bool:
    version_id = payload.get("version_id")
    params = payload.get("params") or {}
    if not params:
        return False
    try:
        rag_settings.save(db, dict(params), user_id=getattr(user, "id", None))
    except ValueError:
        return False
    if version_id:
        row = db.get(RagRetrievalVersion, int(version_id))
        if row is not None:
            for other in (
                db.query(RagRetrievalVersion)
                .filter(RagRetrievalVersion.status == "online")
                .all()
            ):
                if other.id != row.id:
                    other.status = "archived"
            row.status = "online"
            row.published_at = utcnow()
            row.params = rag_settings.retrieval_config(rag_settings.load(db))
    return True


def _restore_chunk(db: Session, payload: dict, user: User | None) -> bool:
    params = payload.get("params") or {}
    if not params:
        return False
    try:
        rag_settings.save(db, dict(params), user_id=getattr(user, "id", None))
    except ValueError:
        return False
    version_id = payload.get("version_id")
    if version_id:
        row = db.get(RagChunkVersion, int(version_id))
        if row is not None:
            for other in (
                db.query(RagChunkVersion)
                .filter(RagChunkVersion.status == "online")
                .all()
            ):
                if other.id != row.id:
                    other.status = "archived"
            row.status = "online"
            row.published_at = utcnow()
            row.params = rag_settings.chunk_values(db)
    index_id = payload.get("index_version_id")
    if index_id and db.get(RagIndexVersion, int(index_id)) is not None:
        rag_settings.publish_index_version(db, int(index_id))
    return True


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
            for field in NODE_FIELDS:
                if field in values:
                    setattr(row, field, values[field])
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

    changed_prompts = _restore_prompts(
        db, content.get("prompts") or {}, user
    )
    retrieval_restored = _restore_retrieval(
        db, content.get("retrieval") or {}, user
    )
    chunk_restored = _restore_chunk(db, content.get("chunk") or {}, user)
    resource_restored = _restore_resources(db, content)

    db.commit()
    return {
        "restored_from": snapshot.version,
        "safety_snapshot_id": safety.id,
        "changed_settings": changed_settings,
        "changed_nodes": changed_nodes,
        "changed_prompts": changed_prompts,
        "retrieval_restored": retrieval_restored,
        "chunk_restored": chunk_restored,
        "resources_restored": resource_restored,
    }
