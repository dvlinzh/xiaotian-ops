from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _resolve_jwt_secret() -> str:
    """签名密钥：环境变量优先，否则生成一个随机密钥落在本机数据目录。

    以前这里是个固定默认串，所有部署共用同一个密钥，等于谁都能自己签一张
    主管令牌。改成随机落盘后，重启不会踢人，但换机器也不会复用。
    """
    from_env = os.getenv("JWT_SECRET", "").strip()
    if from_env:
        return from_env
    path = DATA_DIR / ".jwt_secret"
    try:
        if path.exists():
            stored = path.read_text(encoding="utf-8").strip()
            if len(stored) >= 32:
                return stored
        secret = secrets.token_hex(32)
        path.write_text(secret, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return secret
    except OSError:
        # 磁盘不可写时退回进程内随机：重启后令牌全部失效，但不会共用公开密钥。
        return secrets.token_hex(32)


class Settings:
    app_name: str = "TTZM Chatbot Demo"
    # Agent 代码版本：发布快照与线上状态条都显示它。
    version: str = "0.2.0"
    database_url: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(DATA_DIR / 'app.db').as_posix()}"
    )
    jwt_secret: str = _resolve_jwt_secret()
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))
    cors_origins: list[str] = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if origin.strip()
    ]
    llm_provider: str = os.getenv("LLM_PROVIDER", "deepseek")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
    llm_model: str = os.getenv("LLM_MODEL", "deepseek-chat")
    llm_api_key: str = os.getenv("LLM_API_KEY", os.getenv("DEEPSEEK_API_KEY", ""))
    llm_temperature: float = float(os.getenv("LLM_TEMPERATURE", "0.2"))
    # 回复策略 v2：默认为模型优先；置 0 可回退到确定性模板。
    reply_policy_v2: bool = os.getenv("REPLY_POLICY_V2", "1") == "1"
    # 影子模式：额外生成模型回复并写入 trace，但对客仍发送确定性回复。
    reply_policy_shadow: bool = os.getenv("REPLY_POLICY_SHADOW", "0") == "1"
    # 知识源：db（知识库管理里发布的制度，默认）或 markdown（老的内置文档）。
    knowledge_source: str = os.getenv("KNOWLEDGE_SOURCE", "db")
    knowledge_dir: Path = Path(
        os.getenv("KNOWLEDGE_DIR", str(BASE_DIR.parent / "knowledge"))
    )
    # 快路径：默认开启；FAST_PATH_ENABLED=0 可一键回滚到全量慢路径。
    fast_path_enabled: bool = os.getenv("FAST_PATH_ENABLED", "1") == "1"
    # 快路径检索条数与素材上限；上限按字符数算，避免把整篇制度塞给回复节点。
    fast_top_k: int = int(os.getenv("FAST_TOP_K", "3"))
    fast_max_chars: int = int(os.getenv("FAST_MAX_CHARS", "1200"))
    # 相关性门槛：检索融合分低于该值不进入快路径；默认保守，可按评测调。
    fast_min_score: float = float(os.getenv("FAST_MIN_SCORE", "0.2"))
    # 路由判 fast 的最低置信度；低于该值按 slow 处理。
    fast_confidence_min: float = float(os.getenv("FAST_CONFIDENCE_MIN", "0.8"))
    # 过程展示（对话轨迹）：默认常驻采集与开放；DEBUG_CONSOLE=0 统一关闭。
    debug_console: bool = os.getenv("DEBUG_CONSOLE", "1") == "1"
    # 模型上下文回显最近 bot 原话的条数；设 0 可回退到不加载 bot 原话。
    context_recent_bot_messages: int = int(
        os.getenv("CONTEXT_RECENT_BOT_MESSAGES", "3")
    )
    # Jev 判断模型（ADR-003）：默认关闭，只做摘要复核，启用也不覆盖程序校验。
    # Jev 不是 OpenAI 兼容聊天接口，使用 TypeSafe SystemOne 的结构化判断 API。
    judge_enabled: bool = os.getenv("JUDGE_ENABLED", "0") == "1"
    jev_api_key: str = os.getenv("JEV_API_KEY", os.getenv("TYPESAFE_API_KEY", ""))
    jev_base_url: str = os.getenv("JEV_BASE_URL", "https://api.typesafe.ai")
    jev_path: str = os.getenv("JEV_PATH", "/v1/systemone")
    jev_model: str = os.getenv("JEV_MODEL", "jev-latest")
    evidence_max_bytes: int = int(os.getenv("EVIDENCE_MAX_BYTES", str(5 * 1024 * 1024)))
    evidence_dir: Path = Path(os.getenv("EVIDENCE_DIR", str(DATA_DIR / "evidence")))
    # 工单风险规则与 SLA（缺口 #7/#12）：可配置，不再硬编码。
    priority_high_amount: float = float(os.getenv("PRIORITY_HIGH_AMOUNT", "200"))
    sla_first_response_minutes: int = int(os.getenv("SLA_FIRST_RESPONSE_MINUTES", "10"))
    sla_resolution_minutes: int = int(os.getenv("SLA_RESOLUTION_MINUTES", "30"))
    # 会话等待接管超时（设计 §4）：waiting_human 超过该分钟数记为 overdue。
    conversation_wait_timeout_minutes: int = int(
        os.getenv("CONVERSATION_WAIT_TIMEOUT_MINUTES", "10")
    )
    # 最后一条外发消息后无顾客回复进入静默（ADR-017）。
    conversation_silent_minutes: int = int(
        os.getenv("CONVERSATION_SILENT_MINUTES", "30")
    )
    # 人工认领后未回复：10 分钟安抚顾客，30 分钟退回待接管。
    conversation_human_reassure_minutes: int = int(
        os.getenv("CONVERSATION_HUMAN_REASSURE_MINUTES", "10")
    )
    conversation_human_return_minutes: int = int(
        os.getenv("CONVERSATION_HUMAN_RETURN_MINUTES", "30")
    )
    # 退回待接管队列后仍无人接管：交还 bot 自动接待。
    conversation_bot_return_minutes: int = int(
        os.getenv("CONVERSATION_BOT_RETURN_MINUTES", "60")
    )
    # bot/客服外发后顾客仍不回复：自动暂时关闭会话，顾客再发言可重开。
    conversation_silent_close_minutes: int = int(
        os.getenv("CONVERSATION_SILENT_CLOSE_MINUTES", "30")
    )


settings = Settings()
