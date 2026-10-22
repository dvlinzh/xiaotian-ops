from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


class Settings:
    app_name: str = "TTZM Refund Demo"
    database_url: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(DATA_DIR / 'app.db').as_posix()}"
    )
    jwt_secret: str = os.getenv(
        "JWT_SECRET", "demo-secret-change-me-please-use-32-bytes-minimum"
    )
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
    # DEV 判断模型（ADR-003）：默认关闭，只留接口；启用也不覆盖程序校验。
    judge_enabled: bool = os.getenv("JUDGE_ENABLED", "0") == "1"
    judge_model: str = os.getenv("JUDGE_MODEL", "")
    evidence_max_bytes: int = int(os.getenv("EVIDENCE_MAX_BYTES", str(5 * 1024 * 1024)))
    evidence_dir: Path = Path(os.getenv("EVIDENCE_DIR", str(DATA_DIR / "evidence")))


settings = Settings()
