from __future__ import annotations

import copy
import time

from sqlalchemy.orm import Session

from ..services.settings import get_model_config


class ModelNotConfigured(RuntimeError):
    pass


REASONING_EFFORTS = ("off", "low", "medium", "high")


def _is_transient_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 429 or (isinstance(status, int) and status >= 500):
        return True
    name = type(exc).__name__.lower()
    return any(word in name for word in ("timeout", "connection", "ratelimit"))


def _text_of_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") in ("text", "input_text"):
                    parts.append(str(item.get("text") or ""))
                elif item.get("type") in ("image_url", "input_image"):
                    parts.append("[图片]")
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _estimate_text_tokens(text: str) -> int:
    """保守估算 token：中文按 1 字 1 token，英文/符号按 4 字符 1 token。"""
    if not text:
        return 0
    cjk = sum(1 for char in text if ord(char) > 0x2E80)
    other = len(text) - cjk
    return cjk + max(1, (other + 3) // 4)


def _estimate_message_tokens(message: dict) -> int:
    return 4 + _estimate_text_tokens(_text_of_content(message.get("content")))


def _truncate_text_to_tokens(text: str, limit: int) -> str:
    if limit <= 0 or not text:
        return ""
    if _estimate_text_tokens(text) <= limit:
        return text
    # 中文 1 字 ≈ 1 token；英文按 4 字符 ≈ 1 token。先按较保守的 2 字符/token 截，
    # 再逐步放宽，避免把一个很长的中文提示直接砍半。
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if _estimate_text_tokens(text[:mid]) <= max(1, limit - 8):
            low = mid
        else:
            high = mid - 1
    suffix = "\n…（已按上下文窗口截断）"
    return text[:low].rstrip() + suffix


def _fit_messages_to_context(
    messages: list[dict], context_window: int | None, max_tokens: int
) -> list[dict]:
    """按上下文窗口裁消息：保留 system 和最后一条，优先丢最早的历史。"""
    if not context_window or context_window <= 0:
        return messages
    budget = int(context_window) - int(max_tokens or 0) - 32
    if budget < 64:
        budget = max(64, int(context_window) // 2)
    fitted = copy.deepcopy(messages)
    total = sum(_estimate_message_tokens(item) for item in fitted)
    if total <= budget:
        return fitted

    # 先保留 system + 最后一条，从最早的非 system 消息开始丢。
    while total > budget:
        removable = [
            index
            for index, item in enumerate(fitted)
            if item.get("role") != "system" and index != len(fitted) - 1
        ]
        if not removable:
            break
        drop = removable[0]
        total -= _estimate_message_tokens(fitted[drop])
        fitted.pop(drop)

    # 还超：从最早的非 system 消息开始压缩正文，system 最后才动。
    for index, item in enumerate(fitted):
        if total <= budget:
            break
        if item.get("role") == "system" or index == len(fitted) - 1:
            continue
        content = _text_of_content(item.get("content"))
        current = _estimate_text_tokens(content)
        keep = max(16, current - (total - budget))
        item["content"] = _truncate_text_to_tokens(content, keep)
        total = sum(_estimate_message_tokens(row) for row in fitted)

    if total > budget:
        for index, item in enumerate(fitted):
            if item.get("role") != "system":
                continue
            content = _text_of_content(item.get("content"))
            current = _estimate_text_tokens(content)
            keep = max(32, current - (total - budget))
            item["content"] = _truncate_text_to_tokens(content, keep)
            total = sum(_estimate_message_tokens(row) for row in fitted)

    # 最后保底：只剩一条超长用户消息时，也给它留出可读部分。
    if total > budget:
        for index in range(len(fitted) - 1, -1, -1):
            if fitted[index].get("role") == "system":
                continue
            content = _text_of_content(fitted[index].get("content"))
            keep = max(32, budget - 4)
            fitted[index]["content"] = _truncate_text_to_tokens(content, keep)
            break

    return fitted


def _call_with_retry(call, policy: str | None):
    """按提供商的 retry_policy 重试：none 不重试；default 只重试临时错误；always 总是重试。"""
    mode = (policy or "default").strip()
    retries = 0 if mode == "none" else 2 if mode == "always" else 1
    for attempt in range(retries + 1):
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 - 按策略决定是否继续重试
            if attempt >= retries or (mode == "default" and not _is_transient_error(exc)):
                raise
            time.sleep(0.4 * (attempt + 1))


def _resolve_provider(provider: str | None, model: str) -> str:
    if provider:
        return provider
    name = (model or "").lower()
    if name.startswith("deepseek-"):
        return "deepseek"
    if name.lower().startswith("minimax-"):
        return "minimax"
    if name.startswith(("qwen", "qwq")):
        return "qwen"
    if name.startswith(("o1", "o3", "o4", "gpt-5")):
        return "openai"
    return "openai-compatible"


def _apply_reasoning(
    kwargs: dict,
    *,
    provider: str,
    reasoning_effort: str | None,
    legacy_reasoning: bool,
    model: str = "",
) -> None:
    """把统一的思考强度映射成各家参数。

    - OpenAI 兼容 / OpenAI / DeepSeek：``reasoning_effort``
    - DeepSeek：额外用 ``thinking.type`` 开关思考
    - MiniMax M3.1-Flash：``reasoning_effort``；M3 用 ``thinking.type``
    - 阿里云百炼：``enable_thinking``
    ``off`` 只关思考，不传档位；没显式配置时沿用旧行为（deepseek 固定 high）。
    """
    effort = (reasoning_effort or "").strip()
    if not effort:
        if legacy_reasoning and provider == "deepseek":
            kwargs["reasoning_effort"] = "high"
            kwargs["extra_body"] = {"thinking": {"type": "enabled"}}
        return
    if effort not in REASONING_EFFORTS:
        effort = "medium"

    if provider == "qwen":
        kwargs["extra_body"] = {"enable_thinking": effort != "off"}
        return
    if provider == "minimax":
        if "m3.1" in (model or "").lower():
            # M3.1-Flash 思考常开，只能调深度；off 时保持默认 max。
            if effort != "off":
                kwargs["reasoning_effort"] = effort
        else:
            kwargs["extra_body"] = {
                "thinking": {"type": "disabled" if effort == "off" else "adaptive"}
            }
        return
    if provider == "deepseek":
        kwargs["extra_body"] = {
            "thinking": {"type": "disabled" if effort == "off" else "enabled"}
        }
        if effort != "off":
            kwargs["reasoning_effort"] = effort
        return
    if effort != "off":
        kwargs["reasoning_effort"] = effort


def _responses_completion(
    client,
    messages: list[dict],
    kwargs: dict,
    reasoning_effort: str | None,
    retry_policy: str | None = None,
) -> str:
    """OpenAI Responses 协议：system 走 instructions，其余消息走 input。"""
    system = "\n\n".join(
        str(item.get("content") or "")
        for item in messages
        if item.get("role") == "system"
    ).strip()
    payload = {
        "model": kwargs["model"],
        "input": [
            {"role": item.get("role"), "content": item.get("content")}
            for item in messages
            if item.get("role") != "system"
        ],
    }
    if system:
        payload["instructions"] = system
    if kwargs.get("temperature") is not None:
        payload["temperature"] = kwargs["temperature"]
    if kwargs.get("max_tokens") is not None:
        payload["max_output_tokens"] = kwargs["max_tokens"]
    effort = (reasoning_effort or "").strip()
    if effort and effort != "off":
        payload["reasoning"] = {"effort": effort if effort in REASONING_EFFORTS else "medium"}
    response = _call_with_retry(lambda: client.responses.create(**payload), retry_policy)
    usage = getattr(response, "usage", None)
    if usage is not None:
        try:
            from .core import debug as core_debug

            recorder = core_debug.current_recorder()
            if recorder is not None:
                recorder.record_usage(
                    "",
                    usage.model_dump() if hasattr(usage, "model_dump") else dict(usage),
                )
        except Exception:  # noqa: BLE001 - 记录失败不影响模型调用
            pass
    return getattr(response, "output_text", "") or ""


def chat_completion(
    db: Session,
    messages: list[dict],
    *,
    temperature: float | None = None,
    response_format: dict | None = None,
    max_tokens: int | None = None,
    timeout: float | None = None,
    model: str | None = None,
    protocol: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    reasoning_effort: str | None = None,
    retry_policy: str | None = None,
    reasoning: bool = True,
    context_window: int | None = None,
    top_k: int | None = None,
) -> str:
    cfg = get_model_config(db)
    effective_key = api_key or cfg["api_key"]
    if not effective_key:
        raise ModelNotConfigured("请先在设置中配置模型 API Key")
    from openai import OpenAI

    if context_window is None:
        context_window = cfg.get("context_window")
    if top_k is None:
        top_k = cfg.get("top_k")
    if reasoning_effort is None:
        reasoning_effort = cfg.get("reasoning_effort")
    protocol = protocol or cfg.get("protocol")
    provider = provider or cfg.get("vendor")
    retry_policy = retry_policy or cfg.get("retry_policy")
    effective_model = model or cfg["model"]
    effective_max_tokens = 800 if max_tokens is None else max_tokens
    messages = _fit_messages_to_context(messages, context_window, effective_max_tokens)
    client = OpenAI(
        api_key=effective_key, base_url=base_url or cfg["base_url"], timeout=timeout or 30
    )
    kwargs = {
        "model": effective_model,
        "messages": messages,
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "max_tokens": effective_max_tokens,
    }
    if (protocol or "").strip() == "openai-responses":
        return _responses_completion(
            client, messages, kwargs, reasoning_effort, retry_policy
        )
    _apply_reasoning(
        kwargs,
        provider=_resolve_provider(provider, effective_model),
        reasoning_effort=reasoning_effort,
        legacy_reasoning=reasoning,
        model=effective_model,
    )
    if top_k is not None:
        try:
            top_k_value = int(top_k)
        except (TypeError, ValueError):
            top_k_value = 0
        if top_k_value > 0:
            extra = dict(kwargs.get("extra_body") or {})
            extra["top_k"] = top_k_value
            kwargs["extra_body"] = extra
    if response_format:
        kwargs["response_format"] = response_format

    # 不同供应商对 response_format / top_k 的支持不一致：从强到弱逐档试，不把整个请求判死。
    # json_schema 只有部分供应商支持；DeepSeek 这类只认 json_object，
    # 所以中间要留一档，不能直接跳到"完全没有格式约束"。
    formats: list[dict | None] = []
    if response_format:
        formats.append(response_format)
        if (response_format.get("type") or "") == "json_schema":
            formats.append({"type": "json_object"})
    formats.append(None)

    has_top_k = bool(kwargs.get("extra_body", {}).get("top_k"))
    attempts: list[tuple[dict | None, bool]] = []
    for fmt in formats:
        attempts.append((fmt, has_top_k))
        if has_top_k:
            attempts.append((fmt, False))

    last_error: Exception | None = None
    response = None
    for fmt, use_top_k in attempts:
        trial = dict(kwargs)
        if fmt is None:
            trial.pop("response_format", None)
        else:
            trial["response_format"] = fmt
        if not use_top_k:
            extra = dict(trial.get("extra_body") or {})
            extra.pop("top_k", None)
            if extra:
                trial["extra_body"] = extra
            else:
                trial.pop("extra_body", None)
        try:
            response = _call_with_retry(
                lambda: client.chat.completions.create(**trial), retry_policy
            )
            break
        except Exception as exc:  # noqa: BLE001 - 逐个降级可选参数
            last_error = exc
    if response is None:
        assert last_error is not None
        raise last_error
    # 把真实 token 用量记进本轮 debug 轨迹（评测单条测试与过程展示都用它，不估算）
    usage = getattr(response, "usage", None)
    if usage is not None:
        try:
            from .core import debug as core_debug

            recorder = core_debug.current_recorder()
            if recorder is not None:
                recorder.record_usage(
                    "",
                    usage.model_dump() if hasattr(usage, "model_dump") else dict(usage),
                )
        except Exception:  # noqa: BLE001 - 记录失败不影响模型调用
            pass
    return response.choices[0].message.content or ""
