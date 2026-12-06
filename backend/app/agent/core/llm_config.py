"""按节点 LLM 参数：默认值在代码，覆盖值在 ``llm_node_configs``，变更写审计。

新主链的 LLM 节点只有 ``safety / route / think / respond``；旧 ``planner`` 与
``output_guard`` 的配置行保留在库里但不再读取。``complete_for`` 是节点拿模型的
唯一入口；节点没有停用开关，失败时按配置的降级模型重试。
"""

from __future__ import annotations

import re
from contextvars import ContextVar

from sqlalchemy.orm import Session

from ..llm import REASONING_EFFORTS, chat_completion

# 评测运行可临时覆盖节点参数；只影响当前执行线程，不改全局配置（模型覆盖走 services.settings）。
_current: ContextVar[dict | None] = ContextVar("llm_run_override", default=None)
RUN_OVERRIDE_FIELDS = (
    "temperature",
    "max_tokens",
    "timeout_s",
    "context_window",
    "top_k",
    "reasoning_effort",
    "model_snapshot",
)


def parse_context_window(raw) -> int | None:
    """把模型目录里的上下文窗口（如 1M / 128K / 1000000）转成 token 整数。"""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        value = int(raw)
        return value if value > 0 else None
    text = str(raw).strip().lower().replace(",", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([km]?)", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit == "k":
        number *= 1_000
    elif unit == "m":
        number *= 1_000_000
    value = int(number)
    return value if value > 0 else None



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

# 评测运行可逐节点覆盖模型与参数；只影响当前执行线程，不改全局配置。
_node_current: ContextVar[dict | None] = ContextVar("llm_node_override", default=None)
NODE_OVERRIDE_FIELDS = (
    "model",
    "model_profile_id",
    "temperature",
    "max_tokens",
    "timeout_s",
    "context_window",
    "top_k",
    "reasoning_effort",
    "model_snapshot",
    "fallback",
)


def set_node_overrides(overrides: dict | None) -> None:
    """按节点写入覆盖值：未知节点与非法字段忽略，None 值丢弃。"""
    cleaned: dict[str, dict] = {}
    for node_id, values in (overrides or {}).items():
        if node_id not in NODE_DEFAULTS or not isinstance(values, dict):
            continue
        item = {
            key: value
            for key, value in values.items()
            if key in NODE_OVERRIDE_FIELDS and value is not None
        }
        if item:
            cleaned[node_id] = item
    _node_current.set(cleaned or None)


def get_node_overrides() -> dict:
    return {
        node_id: dict(values)
        for node_id, values in (_node_current.get() or {}).items()
    }


def get_node_override(node_id: str) -> dict:
    return dict((_node_current.get() or {}).get(node_id) or {})


def clear_node_overrides() -> None:
    _node_current.set(None)


FIELD_RANGES: dict[str, tuple[float, float]] = {
    "temperature": (0.0, 2.0),
    "max_tokens": (64, 8192),
    "timeout_s": (5, 300),
    "context_window": (0, 10_000_000),
    "top_k": (0, 1000),
}


class NodeDisabled(RuntimeError):
    """兼容旧调用：节点已不再提供停用开关，正常不会抛出。"""


def get_node_config(db: Session, node_id: str) -> dict:
    """返回节点的生效参数（默认值 + 表内覆盖值）。"""
    from ...models import LLMNodeConfig

    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    default = NODE_DEFAULTS[node_id]
    row = db.get(LLMNodeConfig, node_id)
    config = {
        "node_id": node_id,
        "model": None,
        "model_profile_id": None,
        "model_snapshot": None,
        "fallback": None,
        "reasoning_effort": None,
        "context_window": None,
        "top_k": None,
        **default,
    }
    if row is not None:
        if row.model:
            config["model"] = row.model
        if row.model_profile_id:
            config["model_profile_id"] = row.model_profile_id
        if row.model_snapshot:
            config["model_snapshot"] = dict(row.model_snapshot)
            config["context_window"] = parse_context_window(
                config["model_snapshot"].get("context_window")
            )
            raw_top_k = config["model_snapshot"].get("top_k")
            config["top_k"] = (
                int(raw_top_k)
                if raw_top_k not in (None, "") and str(raw_top_k).isdigit()
                else None
            )
        if row.fallback:
            config["fallback"] = dict(row.fallback)
        if row.reasoning_effort:
            config["reasoning_effort"] = row.reasoning_effort
        for field in (
            "temperature",
            "max_tokens",
            "timeout_s",
            "context_window",
            "top_k",
        ):
            value = getattr(row, field)
            if value is not None:
                config[field] = value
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
    for field in (
        "temperature",
        "max_tokens",
        "timeout_s",
        "context_window",
        "top_k",
    ):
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
        if field in ("context_window", "top_k"):
            cleaned[field] = int(number) or None
        else:
            cleaned[field] = number if field == "temperature" else int(number)
    if "enabled" in values:
        # 节点默认开启，不再接受停用开关；老请求带这个字段直接忽略。
        values = {key: value for key, value in values.items() if key != "enabled"}
    if "model" in values:
        model = (values.get("model") or "").strip()
        if len(model) > 100:
            raise ValueError("model 不能超过 100 个字符")
        cleaned["model"] = model or None
    if "reasoning_effort" in values:
        effort = (values.get("reasoning_effort") or "").strip()
        if effort and effort not in REASONING_EFFORTS:
            raise ValueError("reasoning_effort 必须是 off / low / medium / high")
        cleaned["reasoning_effort"] = effort or None
    return cleaned


# 节点行里实际存的覆盖列；草稿按整行快照存，发布时原样写回。
NODE_RAW_FIELDS = (
    "model",
    "model_profile_id",
    "model_snapshot",
    "fallback",
    "reasoning_effort",
    "context_window",
    "top_k",
    "temperature",
    "max_tokens",
    "timeout_s",
)

# 节点模型参数历史只留最近 5 个上线过的版本
NODE_CONFIG_HISTORY_LIMIT = 5


def node_version_label(values: dict) -> str:
    """历史版本展示用的模型名：优先模型目录名，其次模型 ID。"""
    values = dict(values or {})
    snapshot = values.get("model_snapshot") or {}
    name = str(snapshot.get("profile_name") or "").strip()
    model = str(values.get("model") or "").strip()
    if name and name != "自定义参数":
        return name
    return model or name or "跟随全局"


def _prune_node_config_versions(
    db: Session, keep: int = NODE_CONFIG_HISTORY_LIMIT
) -> None:
    from ...models import LLMNodeConfigVersion

    for node_id in NODE_IDS:
        rows = (
            db.query(LLMNodeConfigVersion)
            .filter(LLMNodeConfigVersion.node_id == node_id)
            .order_by(
                LLMNodeConfigVersion.published_at.desc(),
                LLMNodeConfigVersion.id.desc(),
            )
            .all()
        )
        for row in rows[keep:]:
            db.delete(row)


def list_node_config_versions(
    db: Session, node_id: str, limit: int = NODE_CONFIG_HISTORY_LIMIT
) -> list[dict]:
    """某节点上线过的模型参数版本，按最近上线时间倒序。"""
    from ...models import LLMNodeConfigVersion

    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    rows = (
        db.query(LLMNodeConfigVersion)
        .filter(LLMNodeConfigVersion.node_id == node_id)
        .order_by(
            LLMNodeConfigVersion.published_at.desc(),
            LLMNodeConfigVersion.id.desc(),
        )
        .limit(limit)
        .all()
    )
    items = []
    for row in rows:
        values = dict(row.values or {})
        items.append(
            {
                "id": row.id,
                "node_id": row.node_id,
                "version": "",
                "label": row.label or node_version_label(values),
                "model": values.get("model") or "",
                "model_profile_id": values.get("model_profile_id"),
                "model_snapshot": values.get("model_snapshot"),
                "fallback": values.get("fallback"),
                "temperature": values.get("temperature"),
                "max_tokens": values.get("max_tokens"),
                "timeout_s": values.get("timeout_s"),
                "created_by": row.published_by or "",
                "created_at": row.published_at,
            }
        )
    return items


def save_node_draft_from_version(
    db: Session, node_id: str, version_id: int, user=None
) -> dict:
    """把某条历史版本原样存成草稿；不改线上配置。"""
    from ...models import LLMNodeConfigDraft, LLMNodeConfigVersion

    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    version = db.get(LLMNodeConfigVersion, version_id)
    if version is None or version.node_id != node_id:
        raise ValueError("历史版本不存在")
    values = dict(version.values or {})
    row = db.get(LLMNodeConfigDraft, node_id)
    if row is None:
        row = LLMNodeConfigDraft(node_id=node_id)
        db.add(row)
    row.values = {field: values.get(field) for field in NODE_RAW_FIELDS}
    row.updated_by_id = getattr(user, "id", None)
    db.flush()
    return _node_draft_out(db, row)


def _raw_node_values(db: Session, node_id: str) -> dict:
    """节点行里实际存着的覆盖值；没有行时全为 None。"""
    from ...models import LLMNodeConfig

    row = db.get(LLMNodeConfig, node_id)
    if row is None:
        return {field: None for field in NODE_RAW_FIELDS}
    return {field: getattr(row, field) for field in NODE_RAW_FIELDS}


def resolve_node_values(db: Session, node_id: str, values: dict) -> dict:
    """校验请求体并解析模型选择；返回可写进节点行的列值，不改库。

    ``model_profile_id`` 表示选中某个模型配置：把它的模型参数复制成节点快照；
    ``use_global_model=True`` 表示清掉快照、回到全局模型。
    """
    from ...models import ModelProfile, ModelProvider
    from ...services.model_profiles import snapshot_of

    if node_id not in NODE_DEFAULTS:
        raise KeyError(node_id)
    values = dict(values or {})
    fallback_values = values.pop("fallback", "__absent__")
    use_global = bool(values.pop("use_global_model", False))
    profile_selection = values.pop("model_profile_id", "__absent__")
    custom_selection = values.pop("custom_model", "__absent__")

    cleaned = validate_node_values(node_id, values)

    if use_global:
        cleaned["model"] = None
        cleaned["model_profile_id"] = None
        cleaned["model_snapshot"] = None
        cleaned["context_window"] = None
        cleaned["top_k"] = None
    elif custom_selection != "__absent__":
        if not isinstance(custom_selection, dict):
            raise ValueError("custom_model 必须是对象")
        try:
            provider_id = int(custom_selection.get("provider_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("custom_model.provider_id 必须是整数") from exc
        provider = db.get(ModelProvider, provider_id)
        if provider is None:
            raise ValueError("模型提供商不存在")
        if not provider.enabled:
            raise ValueError("模型提供商已停用")
        model = str(custom_selection.get("model") or "").strip()
        if not model:
            raise ValueError("自定义模型 ID 不能为空")
        if len(model) > 100:
            raise ValueError("自定义模型 ID 不能超过 100 个字符")
        custom_ctx = custom_selection.get("context_window")
        custom_top_k = custom_selection.get("top_k")
        if custom_ctx is not None:
            try:
                custom_ctx = int(custom_ctx) or None
            except (TypeError, ValueError) as exc:
                raise ValueError("custom_model.context_window 必须是整数") from exc
        if custom_top_k is not None:
            try:
                custom_top_k = int(custom_top_k) or None
            except (TypeError, ValueError) as exc:
                raise ValueError("custom_model.top_k 必须是整数") from exc
        cleaned["model_profile_id"] = None
        cleaned["model"] = model
        cleaned["model_snapshot"] = {
            "profile_id": None,
            "profile_name": "自定义参数",
            "model": model,
            "context_window": str(custom_ctx) if custom_ctx else "",
            "max_output_tokens": "",
            "top_k": custom_top_k,
            "input_text": True,
            "input_image": True,
            "reasoning_effort": cleaned.get("reasoning_effort") or "off",
            "reasoning_label": "",
            "provider_id": provider.id,
            "provider_key": provider.key,
            "provider_name": provider.name,
            "protocol": provider.protocol,
            "protocol_label": provider.protocol,
            "vendor": provider.vendor,
            "vendor_label": provider.vendor,
            "base_url": provider.base_url or "",
        }
        if "context_window" not in values:
            cleaned["context_window"] = custom_ctx
        if "top_k" not in values:
            cleaned["top_k"] = custom_top_k
    elif profile_selection != "__absent__" and profile_selection is not None:
        try:
            profile_id = int(profile_selection)
        except (TypeError, ValueError) as exc:
            raise ValueError("model_profile_id 必须是整数") from exc
        profile = db.get(ModelProfile, profile_id)
        if profile is None:
            raise ValueError("模型配置不存在")
        if not profile.enabled:
            raise ValueError("这条模型已停用")
        provider = db.get(ModelProvider, profile.provider_id)
        if provider is None:
            raise ValueError("模型提供商不存在")
        if not provider.enabled:
            raise ValueError("模型提供商已停用")
        cleaned["model_profile_id"] = profile.id
        cleaned["model_snapshot"] = snapshot_of(profile, provider)
        # model 列同步一份模型 ID，兼容只读该列的旧页面与评测选项。
        cleaned["model"] = profile.model
        # 换模型时默认跟随新模型的思考强度；显式传了 reasoning_effort 才保留节点覆盖。
        if "reasoning_effort" not in values:
            cleaned["reasoning_effort"] = None
        # 换模型时上下文 / top_k 默认跟随新模型目录；显式传了才保留节点覆盖。
        if "context_window" not in values:
            cleaned["context_window"] = None
        if "top_k" not in values:
            cleaned["top_k"] = None

    if fallback_values != "__absent__":
        cleaned["fallback"] = _resolve_fallback(db, node_id, fallback_values)

    return cleaned


def _resolve_fallback(db: Session, node_id: str, values) -> dict | None:
    """解析降级模型配置；没选模型时视为不启用降级。"""
    if values is None:
        return None
    if not isinstance(values, dict):
        raise ValueError("fallback 必须是对象")
    values = dict(values)
    # 降级只有一级，不允许再嵌套。
    values.pop("fallback", None)
    if not values:
        return None
    cleaned = resolve_node_values(db, node_id, values)
    has_model = bool(
        cleaned.get("model")
        or cleaned.get("model_profile_id")
        or cleaned.get("model_snapshot")
    )
    return cleaned if has_model else None


def save_node_config(db: Session, node_id: str, values: dict, user=None) -> dict:
    """保存覆盖值并写 before/after 审计；返回保存后的生效参数。"""
    from ...models import LLMNodeConfig, LLMNodeConfigEvent

    cleaned = resolve_node_values(db, node_id, values)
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


def _node_draft_out(db: Session, row) -> dict:
    from ...models import User

    actor = db.get(User, row.updated_by_id) if row.updated_by_id else None
    return {
        "node_id": row.node_id,
        "values": dict(row.values or {}),
        "updated_by": (actor.name if actor else "") or "",
        "updated_at": row.updated_at,
    }


def list_node_drafts(db: Session) -> list[dict]:
    from ...models import LLMNodeConfigDraft

    rows = {row.node_id: row for row in db.query(LLMNodeConfigDraft).all()}
    return [_node_draft_out(db, rows[node_id]) for node_id in NODE_IDS if node_id in rows]


def save_node_draft(db: Session, node_id: str, values: dict, user=None) -> dict:
    """保存节点草稿：只写草稿行，不动线上生效配置。"""
    from ...models import LLMNodeConfigDraft

    cleaned = resolve_node_values(db, node_id, values)
    merged = {**_raw_node_values(db, node_id), **cleaned}
    row = db.get(LLMNodeConfigDraft, node_id)
    if row is None:
        row = LLMNodeConfigDraft(node_id=node_id)
        db.add(row)
    row.values = merged
    row.updated_by_id = getattr(user, "id", None)
    db.flush()
    return _node_draft_out(db, row)


def publish_node_drafts(db: Session, user=None) -> list[str]:
    """把四份草稿一起写进生效行，逐节点写审计 + 旧配置留档，然后清掉草稿。"""
    from ...models import (
        LLMNodeConfig,
        LLMNodeConfigDraft,
        LLMNodeConfigEvent,
        LLMNodeConfigVersion,
        User,
        utcnow,
    )

    drafts = {row.node_id: row for row in db.query(LLMNodeConfigDraft).all()}
    published: list[str] = []
    for node_id in NODE_IDS:
        draft = drafts.get(node_id)
        if draft is None:
            continue
        values = dict(draft.values or {})
        before = get_node_config(db, node_id)
        row = db.get(LLMNodeConfig, node_id)
        # 发布前先把旧线上配置留档：历史版本只存上线过的版本。
        before_raw: dict | None = None
        before_actor = ""
        before_at = None
        if row is not None:
            before_raw = {field: getattr(row, field) for field in NODE_RAW_FIELDS}
            before_at = row.updated_at
            actor = db.get(User, row.updated_by_id) if row.updated_by_id else None
            before_actor = (actor.name if actor else "") or ""
        else:
            row = LLMNodeConfig(node_id=node_id)
            db.add(row)
        for field in NODE_RAW_FIELDS:
            if field in values:
                setattr(row, field, values[field])
        row.updated_by_id = getattr(user, "id", None)
        db.flush()
        after = get_node_config(db, node_id)
        if before_raw is not None and before != after:
            db.add(
                LLMNodeConfigVersion(
                    node_id=node_id,
                    values=before_raw,
                    label=node_version_label(before_raw),
                    published_by=before_actor,
                    published_at=before_at or utcnow(),
                )
            )
        db.add(
            LLMNodeConfigEvent(
                node_id=node_id,
                actor_id=getattr(user, "id", None),
                before=before,
                after=after,
            )
        )
        db.delete(draft)
        published.append(node_id)
    db.flush()
    _prune_node_config_versions(db)
    db.flush()
    return published


def complete_for(db: Session, messages: list[dict], *, node_id: str, **kwargs):
    """节点级模型入口：读配置并调用 chat_completion；失败按降级模型重试一次。

    参数优先序：调用方显式传入 > 逐节点覆盖 > 全局运行期覆盖（评测）> 节点快照/配置/默认值。
    节点选了模型配置时，模型、提供方、Base URL、思考强度按选中时的快照走；
    API Key 跟着模型配置走（配置里留空则回落全局），换密钥不需要重新选节点。
    """
    config = get_node_config(db, node_id)
    node_override = get_node_override(node_id)
    run_override = _current.get() or {}

    def pick(field: str):
        value = node_override.get(field)
        if value is None:
            value = run_override.get(field)
        return value if value is not None else config[field]

    snapshot = node_override.get("model_snapshot") or config.get("model_snapshot") or {}
    run_snapshot = run_override.get("model_snapshot") or {}
    if run_snapshot:
        snapshot = run_snapshot
    # 评测/单次运行显式覆盖了模型：模型参数以覆盖值为准，回到全局连接信息。
    # 会话冻结带的是完整模型快照，不能再按“只换模型名”处理。
    override_model = run_snapshot.get("model") or (
        node_override.get("model") if not node_override.get("model_snapshot") else None
    )
    if override_model and not run_snapshot:
        model = override_model
        provider = None
        protocol = "openai-chat"
        base_url = None
        api_key = None
        reasoning_effort = None
        retry_policy = None
    else:
        model = snapshot.get("model") or config["model"]
        provider = snapshot.get("vendor") if snapshot else None
        protocol = snapshot.get("protocol") if snapshot else None
        base_url = snapshot.get("base_url") if snapshot else None
        reasoning_effort = (
            node_override.get("reasoning_effort")
            or config.get("reasoning_effort")
            or (snapshot.get("reasoning_effort") if snapshot else None)
        )
        api_key = None
        retry_policy = None
        provider_id = snapshot.get("provider_id")
        if provider_id:
            from ...models import ModelProvider
            from ...services.model_profiles import provider_runtime

            provider_row = db.get(ModelProvider, provider_id)
            if provider_row is not None:
                runtime = provider_runtime(db, provider_row)
                api_key = runtime["api_key"]
                retry_policy = runtime["retry_policy"]
                protocol = protocol or runtime["protocol"]
                if not base_url:
                    base_url = runtime["base_url"]

    context_window = pick("context_window")
    if isinstance(context_window, str):
        context_window = parse_context_window(context_window)
    top_k = pick("top_k")
    if isinstance(top_k, str):
        top_k = int(top_k) if top_k.isdigit() else None
    reasoning_effort = (
        node_override.get("reasoning_effort")
        or run_override.get("reasoning_effort")
        or reasoning_effort
    )

    kwargs.setdefault("temperature", pick("temperature"))
    kwargs.setdefault("max_tokens", pick("max_tokens"))
    kwargs.setdefault("timeout", pick("timeout_s"))
    kwargs.setdefault("context_window", context_window)
    kwargs.setdefault("top_k", top_k)
    kwargs.setdefault("model", model)
    kwargs.setdefault("protocol", protocol)
    kwargs.setdefault("provider", provider)
    kwargs.setdefault("base_url", base_url)
    kwargs.setdefault("api_key", api_key)
    kwargs.setdefault("reasoning_effort", reasoning_effort)
    kwargs.setdefault("retry_policy", retry_policy)

    try:
        return chat_completion(db, messages, **kwargs)
    except Exception as primary_error:  # noqa: BLE001 - 一级失败才切一次降级
        # 评测显式指定的模型不做降级，避免结果混进别的模型。
        if override_model:
            raise
        fallback = node_override.get("fallback") or config.get("fallback") or {}
        fallback_snapshot = fallback.get("model_snapshot") or {}
        fallback_model = str(
            fallback_snapshot.get("model") or fallback.get("model") or ""
        ).strip()
        if not fallback_model:
            raise

        fallback_provider = fallback_snapshot.get("vendor") if fallback_snapshot else None
        fallback_protocol = fallback_snapshot.get("protocol") if fallback_snapshot else None
        fallback_base_url = fallback_snapshot.get("base_url") if fallback_snapshot else None
        fallback_api_key = None
        fallback_retry = None
        fallback_provider_id = fallback_snapshot.get("provider_id")
        if fallback_provider_id:
            from ...models import ModelProvider
            from ...services.model_profiles import provider_runtime

            fallback_provider_row = db.get(ModelProvider, fallback_provider_id)
            if fallback_provider_row is not None:
                runtime = provider_runtime(db, fallback_provider_row)
                fallback_api_key = runtime["api_key"]
                fallback_retry = runtime["retry_policy"]
                fallback_protocol = fallback_protocol or runtime["protocol"]
                if not fallback_base_url:
                    fallback_base_url = runtime["base_url"]

        fallback_kwargs = dict(kwargs)
        fallback_kwargs.update(
            {
                "model": fallback_model,
                "provider": fallback_provider,
                "protocol": fallback_protocol,
                "base_url": fallback_base_url,
                "api_key": fallback_api_key,
                "retry_policy": fallback_retry or kwargs.get("retry_policy"),
            }
        )
        for field, target in (
            ("temperature", "temperature"),
            ("max_tokens", "max_tokens"),
            ("timeout_s", "timeout"),
            ("context_window", "context_window"),
            ("top_k", "top_k"),
        ):
            value = fallback.get(field)
            if value is not None:
                fallback_kwargs[target] = value
        # 降级模型没单独写上下文 / top_k 时，优先用它的模型快照，而不是沿用一级。
        if fallback.get("context_window") is None:
            snapshot_context = parse_context_window(
                fallback_snapshot.get("context_window")
            )
            if snapshot_context is not None:
                fallback_kwargs["context_window"] = snapshot_context
        if fallback.get("top_k") is None:
            snapshot_top_k = fallback_snapshot.get("top_k")
            if snapshot_top_k is not None:
                fallback_kwargs["top_k"] = snapshot_top_k
        fallback_reasoning = fallback.get("reasoning_effort") or (
            fallback_snapshot.get("reasoning_effort") if fallback_snapshot else None
        )
        if fallback_reasoning:
            fallback_kwargs["reasoning_effort"] = fallback_reasoning

        try:
            return chat_completion(db, messages, **fallback_kwargs)
        except Exception as fallback_error:
            raise fallback_error from primary_error
