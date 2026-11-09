from __future__ import annotations

from sqlalchemy.orm import Session

from ..services.settings import get_model_config


class ModelNotConfigured(RuntimeError):
    pass


def chat_completion(
    db: Session,
    messages: list[dict],
    *,
    temperature: float | None = None,
    response_format: dict | None = None,
    max_tokens: int | None = None,
    timeout: float | None = None,
    model: str | None = None,
) -> str:
    cfg = get_model_config(db)
    if not cfg["api_key"]:
        raise ModelNotConfigured("请先在设置中配置模型 API Key")
    from openai import OpenAI

    client = OpenAI(
        api_key=cfg["api_key"], base_url=cfg["base_url"], timeout=timeout or 30
    )
    kwargs = {
        "model": model or cfg["model"],
        "messages": messages,
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "max_tokens": 800 if max_tokens is None else max_tokens,
    }
    # deepseek-flash 使用 high 思考档位（用户指定）；非 DeepSeek 模型不传。
    if str(kwargs["model"]).startswith("deepseek-"):
        kwargs["reasoning_effort"] = "high"
        kwargs["extra_body"] = {"thinking": {"type": "enabled"}}
    if response_format:
        kwargs["response_format"] = response_format
    try:
        response = client.chat.completions.create(**kwargs)
    except Exception:
        if response_format:
            kwargs.pop("response_format", None)
            response = client.chat.completions.create(**kwargs)
        else:
            raise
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
