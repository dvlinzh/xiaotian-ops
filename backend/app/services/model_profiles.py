"""模型提供商 + 模型目录：运营侧维护，节点从模型目录里选并复制快照。

结构参照 DSH：一个提供商一套连接信息（地址 / 密钥 / 协议），
下面挂多个模型（模型 ID、显示名称、上下文窗口、最大输出、输入类型、思考强度）。
温度 / 最大输出 / 超时仍归节点自己。API Key 加密存储，接口只回末四位。
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..models import (
    LLMNodeConfig,
    ModelProfile,
    ModelProvider,
    ModelProviderEvent,
    User,
)
from .settings import decrypt, encrypt, get_model_config

PROTOCOLS = {
    "openai-chat": "OpenAI Chat Completions",
    "openai-responses": "OpenAI Responses",
}
VENDORS = {
    "deepseek": "DeepSeek",
    "qwen": "阿里云百炼",
    "openai": "OpenAI",
    "minimax": "MiniMax",
    "openai-compatible": "其他 OpenAI 兼容",
}
RETRY_POLICIES = {
    "default": "默认（仅临时错误）",
    "none": "不重试",
    "always": "总是重试",
}
REASONING_LEVELS = ("off", "low", "medium", "high")
REASONING_LABELS = {"off": "关闭", "low": "低", "medium": "中", "high": "高"}

PROVIDER_PRESETS = [
    {
        "key": "deepseek-official",
        "name": "DeepSeek",
        "protocol": "openai-chat",
        "vendor": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
    },
    {
        "key": "openai",
        "name": "OpenAI",
        "protocol": "openai-chat",
        "vendor": "openai",
        "base_url": "https://api.openai.com/v1",
    },
    {
        "key": "qwen",
        "name": "阿里云百炼",
        "protocol": "openai-chat",
        "vendor": "qwen",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    },
    {
        "key": "kimi",
        "name": "Kimi",
        "protocol": "openai-chat",
        "vendor": "openai-compatible",
        "base_url": "https://api.moonshot.cn/v1",
    },
    {
        "key": "zhipu",
        "name": "智谱 GLM",
        "protocol": "openai-chat",
        "vendor": "openai-compatible",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
    },
]

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9-]{1,59}$")


def list_presets() -> list[dict]:
    return list(PROVIDER_PRESETS)


def _clean_key(raw: str) -> str:
    key = (raw or "").strip().lower()
    if not KEY_PATTERN.match(key):
        raise ValueError("Provider ID 要小写字母开头，只能包含小写字母、数字和连字符")
    return key


def _clean_name(raw: str) -> str:
    name = (raw or "").strip()
    if not name:
        raise ValueError("显示名称不能为空")
    if len(name) > 100:
        raise ValueError("显示名称不能超过 100 个字符")
    return name


def _clean_protocol(raw: str) -> str:
    protocol = (raw or "").strip() or "openai-chat"
    if protocol not in PROTOCOLS:
        raise ValueError(f"未知 API 协议：{protocol}")
    return protocol


def _clean_vendor(raw: str | None) -> str:
    vendor = (raw or "").strip() or "openai-compatible"
    if vendor not in VENDORS:
        raise ValueError(f"未知供应商类型：{vendor}")
    return vendor


def _clean_base_url(raw: str) -> str:
    base_url = (raw or "").strip()
    if len(base_url) > 300:
        raise ValueError("API 地址不能超过 300 个字符")
    if base_url and not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ValueError("API 地址需要以 http:// 或 https:// 开头")
    return base_url


def _clean_reasoning(raw: str) -> str:
    value = (raw or "").strip() or "medium"
    if value not in REASONING_LEVELS:
        raise ValueError(f"思考强度只能是 {' / '.join(REASONING_LEVELS)}")
    return value


def _clean_retry(raw: str) -> str:
    value = (raw or "").strip() or "default"
    if value not in RETRY_POLICIES:
        raise ValueError(f"未知重试策略：{value}")
    return value


def _used_by_nodes(db: Session, profile_id: int) -> list[str]:
    rows = (
        db.query(LLMNodeConfig.node_id)
        .filter(LLMNodeConfig.model_profile_id == profile_id)
        .all()
    )
    return sorted(row[0] for row in rows)


def _provider_nodes(db: Session, provider_id: int) -> list[str]:
    rows = (
        db.query(LLMNodeConfig.node_id)
        .join(ModelProfile, ModelProfile.id == LLMNodeConfig.model_profile_id)
        .filter(ModelProfile.provider_id == provider_id)
        .all()
    )
    return sorted({row[0] for row in rows})


def _model_out(db: Session, row: ModelProfile) -> dict:
    return {
        "id": row.id,
        "model": row.model,
        "name": row.name or row.model,
        "context_window": row.context_window or "",
        "max_output_tokens": row.max_output_tokens or "",
        "top_k": row.top_k,
        "input_text": bool(row.input_text),
        "input_image": bool(row.input_image),
        "reasoning_effort": row.reasoning_effort,
        "reasoning_label": REASONING_LABELS.get(row.reasoning_effort, row.reasoning_effort),
        "enabled": bool(row.enabled),
        "sort_order": row.sort_order,
        "used_by_nodes": _used_by_nodes(db, row.id),
    }


def _api_key_info(db: Session, provider: ModelProvider) -> dict:
    global_cfg = get_model_config(db)
    own_key = (
        decrypt(provider.api_key_encrypted or "")
        if provider.api_key_encrypted
        else ""
    )
    if own_key:
        source, last4 = "provider", own_key[-4:]
    elif global_cfg["api_key"]:
        source, last4 = "global", global_cfg["api_key"][-4:]
    else:
        source, last4 = "none", ""
    return {
        "api_key_set": source != "none",
        "api_key_source": source,
        "api_key_last4": last4,
    }


def provider_out(db: Session, provider: ModelProvider) -> dict:
    models = (
        db.query(ModelProfile)
        .filter(ModelProfile.provider_id == provider.id)
        .order_by(ModelProfile.sort_order.asc(), ModelProfile.id.asc())
        .all()
    )
    return {
        "id": provider.id,
        "key": provider.key,
        "name": provider.name,
        "protocol": provider.protocol,
        "protocol_label": PROTOCOLS.get(provider.protocol, provider.protocol),
        "vendor": provider.vendor,
        "vendor_label": VENDORS.get(provider.vendor, provider.vendor),
        "base_url": provider.base_url or "",
        "retry_policy": provider.retry_policy,
        "retry_label": RETRY_POLICIES.get(provider.retry_policy, provider.retry_policy),
        "is_custom": bool(provider.is_custom),
        "enabled": bool(provider.enabled),
        "sort_order": provider.sort_order,
        **_api_key_info(db, provider),
        "models": [_model_out(db, row) for row in models],
        "used_by_nodes": _provider_nodes(db, provider.id),
        "created_at": provider.created_at,
        "updated_at": provider.updated_at,
    }


def list_providers(db: Session) -> list[dict]:
    rows = (
        db.query(ModelProvider)
        .order_by(ModelProvider.sort_order.asc(), ModelProvider.id.asc())
        .all()
    )
    return [provider_out(db, row) for row in rows]


def get_provider(db: Session, provider_id: int) -> ModelProvider:
    row = db.get(ModelProvider, provider_id)
    if row is None:
        raise KeyError(provider_id)
    return row


def _audit_payload(db: Session, provider: ModelProvider | None) -> dict:
    if provider is None:
        return {}
    out = provider_out(db, provider)
    return {
        "key": out["key"],
        "name": out["name"],
        "protocol": out["protocol"],
        "vendor": out["vendor"],
        "base_url": out["base_url"],
        "retry_policy": out["retry_policy"],
        "enabled": out["enabled"],
        "api_key_set": out["api_key_set"],
        "models": [
            {
                "id": item["id"],
                "model": item["model"],
                "name": item["name"],
                "context_window": item["context_window"],
                "max_output_tokens": item["max_output_tokens"],
                "top_k": item["top_k"],
                "reasoning_effort": item["reasoning_effort"],
                "enabled": item["enabled"],
            }
            for item in out["models"]
        ],
    }


def _clean_model_values(values: dict, index: int) -> dict:
    model = (values.get("model") or "").strip()
    if not model:
        raise ValueError(f"模型 {index}: 模型 ID 不能为空")
    if len(model) > 100:
        raise ValueError(f"模型 {index}: 模型 ID 不能超过 100 个字符")
    name = (values.get("name") or "").strip() or model
    if len(name) > 100:
        raise ValueError(f"模型 {index}: 显示名称不能超过 100 个字符")
    context = (values.get("context_window") or "").strip()
    output = (values.get("max_output_tokens") or "").strip()
    if len(context) > 30 or len(output) > 30:
        raise ValueError(f"模型 {index}: 上下文窗口 / 最大输出不能超过 30 个字符")
    raw_top_k = values.get("top_k")
    top_k: int | None = None
    if raw_top_k not in (None, ""):
        try:
            top_k = int(raw_top_k)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"模型 {index}: top_k 必须是整数") from exc
        if not 0 <= top_k <= 1000:
            raise ValueError(f"模型 {index}: top_k 必须在 0 到 1000 之间")
        top_k = top_k or None
    enabled = values.get("enabled")
    return {
        "model": model,
        "name": name,
        "context_window": context,
        "max_output_tokens": output,
        "top_k": top_k,
        "input_text": bool(values.get("input_text", True)),
        "input_image": bool(values.get("input_image", False)),
        "reasoning_effort": _clean_reasoning(values.get("reasoning_effort", "off")),
        "enabled": True if enabled is None else bool(enabled),
        "sort_order": index,
    }


def _replace_models(
    db: Session, provider: ModelProvider, items: list[dict], user: User | None = None
) -> None:
    existing = (
        db.query(ModelProfile).filter(ModelProfile.provider_id == provider.id).all()
    )
    existing_by_id = {row.id: row for row in existing}
    kept_ids: set[int] = set()
    for index, values in enumerate(items):
        cleaned = _clean_model_values(values, index + 1)
        raw_id = values.get("id")
        row = existing_by_id.get(raw_id) if isinstance(raw_id, int) else None
        if row is None:
            row = ModelProfile(provider_id=provider.id)
            db.add(row)
        for field, value in cleaned.items():
            setattr(row, field, value)
        db.flush()
        kept_ids.add(row.id)
    for row in existing:
        if row.id in kept_ids:
            continue
        used = _used_by_nodes(db, row.id)
        if used:
            raise ValueError(
                f"模型「{row.name or row.model}」仍被节点使用：{', '.join(used)}，请先换掉"
            )
        db.delete(row)
    db.flush()


def create_provider(
    db: Session, values: dict, user: User | None = None
) -> ModelProvider:
    key = _clean_key(values.get("key", ""))
    name = _clean_name(values.get("name", ""))
    if db.query(ModelProvider.id).filter(ModelProvider.key == key).first():
        raise ValueError(f"Provider ID 已存在：{key}")
    api_key = (values.get("api_key") or "").strip()
    enabled = values.get("enabled")
    provider = ModelProvider(
        key=key,
        name=name,
        protocol=_clean_protocol(values.get("protocol", "")),
        vendor=_clean_vendor(values.get("vendor")),
        base_url=_clean_base_url(values.get("base_url", "")),
        retry_policy=_clean_retry(values.get("retry_policy", "")),
        is_custom=bool(values.get("is_custom", True)),
        enabled=True if enabled is None else bool(enabled),
        api_key_encrypted=encrypt(api_key) if api_key else None,
        sort_order=int(values.get("sort_order") or 0),
        created_by_id=getattr(user, "id", None),
        updated_by_id=getattr(user, "id", None),
    )
    db.add(provider)
    db.flush()
    models = values.get("models")
    if models:
        _replace_models(db, provider, list(models), user)
    db.add(
        ModelProviderEvent(
            provider_id=provider.id,
            actor_id=getattr(user, "id", None),
            action="create",
            before={},
            after=_audit_payload(db, provider),
        )
    )
    db.flush()
    return provider


def update_provider(
    db: Session, provider_id: int, values: dict, user: User | None = None
) -> ModelProvider:
    provider = get_provider(db, provider_id)
    before = _audit_payload(db, provider)

    if "key" in values:
        key = _clean_key(values.get("key", ""))
        duplicate = (
            db.query(ModelProvider.id)
            .filter(ModelProvider.key == key, ModelProvider.id != provider.id)
            .first()
        )
        if duplicate:
            raise ValueError(f"Provider ID 已存在：{key}")
        provider.key = key
    if "name" in values:
        provider.name = _clean_name(values.get("name", ""))
    if "protocol" in values:
        provider.protocol = _clean_protocol(values.get("protocol", ""))
    if "vendor" in values:
        provider.vendor = _clean_vendor(values.get("vendor"))
    if "base_url" in values:
        provider.base_url = _clean_base_url(values.get("base_url", ""))
    if "retry_policy" in values:
        provider.retry_policy = _clean_retry(values.get("retry_policy", ""))
    if "is_custom" in values:
        provider.is_custom = bool(values.get("is_custom"))
    if "enabled" in values and values.get("enabled") is not None:
        provider.enabled = bool(values["enabled"])
    if "sort_order" in values and values.get("sort_order") is not None:
        provider.sort_order = int(values["sort_order"])
    # None = 不改密钥；空串 = 清除并跟随全局；其他 = 重新加密保存。
    if "api_key" in values and values.get("api_key") is not None:
        api_key = str(values.get("api_key") or "").strip()
        provider.api_key_encrypted = encrypt(api_key) if api_key else None
    if "models" in values and values.get("models") is not None:
        _replace_models(db, provider, list(values["models"]), user)

    provider.updated_by_id = getattr(user, "id", None)
    db.flush()
    db.add(
        ModelProviderEvent(
            provider_id=provider.id,
            actor_id=getattr(user, "id", None),
            action="update",
            before=before,
            after=_audit_payload(db, provider),
        )
    )
    db.flush()
    return provider


def delete_provider(
    db: Session, provider_id: int, user: User | None = None
) -> None:
    provider = get_provider(db, provider_id)
    used_by = _provider_nodes(db, provider_id)
    if used_by:
        raise ValueError(f"仍有节点在用这个提供商的模型：{', '.join(used_by)}，请先换掉")
    db.add(
        ModelProviderEvent(
            provider_id=provider.id,
            actor_id=getattr(user, "id", None),
            action="delete",
            before=_audit_payload(db, provider),
            after={},
        )
    )
    db.query(ModelProfile).filter(ModelProfile.provider_id == provider.id).delete()
    db.delete(provider)
    db.flush()


def snapshot_of(profile: ModelProfile, provider: ModelProvider) -> dict:
    """节点选中时复制的参数副本；不含 API Key 密文。"""
    return {
        "profile_id": profile.id,
        "profile_name": profile.name or profile.model,
        "model": profile.model,
        "context_window": profile.context_window or "",
        "max_output_tokens": profile.max_output_tokens or "",
        "top_k": profile.top_k,
        "input_text": bool(profile.input_text),
        "input_image": bool(profile.input_image),
        "reasoning_effort": profile.reasoning_effort,
        "reasoning_label": REASONING_LABELS.get(
            profile.reasoning_effort, profile.reasoning_effort
        ),
        "provider_id": provider.id,
        "provider_key": provider.key,
        "provider_name": provider.name,
        "protocol": provider.protocol,
        "protocol_label": PROTOCOLS.get(provider.protocol, provider.protocol),
        "vendor": provider.vendor,
        "vendor_label": VENDORS.get(provider.vendor, provider.vendor),
        "base_url": provider.base_url or "",
    }


def provider_runtime(db: Session, provider: ModelProvider) -> dict:
    """运行时取值：提供商自己的密钥优先，留空回落全局。"""
    global_cfg = get_model_config(db)
    own_key = (
        decrypt(provider.api_key_encrypted or "")
        if provider.api_key_encrypted
        else ""
    )
    return {
        "protocol": provider.protocol,
        "vendor": provider.vendor,
        "base_url": provider.base_url or global_cfg["base_url"],
        "api_key": own_key or global_cfg["api_key"],
        "retry_policy": provider.retry_policy,
    }
