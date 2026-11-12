from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import (
    auth,
    chat,
    conversation_rules,
    conversations,
    demo,
    eval_cases,
    eval_datasets,
    eval_evaluators,
    eval_experiments,
    observe,
    products,
    releases,
    settings as settings_api,
    tickets,
)
from .config import settings
from .db import SessionLocal, ensure_schema
from .seed import seed_if_empty
from .services.conversation_rules import SWEEP_INTERVAL_SECONDS, sweep

logger = logging.getLogger(__name__)


def _sweep_once() -> None:
    """跑一次会话规则扫描；只写库，不调模型。"""
    db = SessionLocal()
    try:
        result = sweep(db)
        db.commit()
        if result["processed"]:
            logger.info("会话规则扫描：%s", result["by_rule"])
    except Exception:  # noqa: BLE001 - 扫描失败不影响服务
        db.rollback()
        logger.exception("会话规则扫描失败")
    finally:
        db.close()


async def _rules_loop() -> None:
    """每 60 秒扫一次全部未关闭会话。"""
    while True:
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(_sweep_once)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 单次失败不影响下一轮
            logger.exception("会话规则定时任务异常")


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    seed_if_empty()
    rules_task = asyncio.create_task(_rules_loop())
    try:
        yield
    finally:
        rules_task.cancel()
        with suppress(asyncio.CancelledError):
            await rules_task


app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(conversations.agents_router)
app.include_router(conversation_rules.router)
app.include_router(eval_cases.router)
app.include_router(eval_datasets.router)
app.include_router(eval_evaluators.router)
app.include_router(eval_experiments.router)
app.include_router(observe.router)
app.include_router(tickets.router)
app.include_router(products.router)
app.include_router(settings_api.router)
app.include_router(releases.router)
app.include_router(demo.router)


@app.get("/api/health")
def health():
    return {"ok": True, "app": settings.app_name, "version": settings.version}
