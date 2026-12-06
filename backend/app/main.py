from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import (
    auth,
    chat,
    conversation_rules,
    conversations,
    copilot,
    showcase,
    diagnosis,
    eval_cases,
    eval_datasets,
    eval_evaluators,
    eval_experiments,
    feedback,
    integrations,
    inbox,
    knowledge,
    knowledge_admin,
    observe,
    orders,
    products,
    rag_admin,
    release,
    resources,
    settings as settings_api,
    stats,
    tickets,
    users,
)
from .config import settings
from .db import SessionLocal, ensure_schema
from .permission_guard import permission_guard
from .seed import ensure_showcase_session_channels, ensure_integrations_permission, seed_if_empty
from .services.conversation_rules import SWEEP_INTERVAL_SECONDS, sweep
from .services.eval_recovery import recover_interrupted_evals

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
    ensure_integrations_permission()
    ensure_showcase_session_channels()
    # 后台评测线程不跨进程：上次中断遗留的「运行中」在这里收敛成失败。
    db = SessionLocal()
    try:
        recover_interrupted_evals(db)
    except Exception:  # noqa: BLE001 - 恢复失败不影响服务启动
        db.rollback()
        logger.exception("评测任务恢复失败")
    finally:
        db.close()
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
guard = [Depends(permission_guard)]

app.include_router(auth.router)
app.include_router(users.router, dependencies=guard)
app.include_router(chat.router)
app.include_router(conversations.router, dependencies=guard)
app.include_router(conversations.agents_router, dependencies=guard)
app.include_router(copilot.router, dependencies=guard)
app.include_router(inbox.router, dependencies=guard)
app.include_router(conversation_rules.router, dependencies=guard)
app.include_router(orders.router, dependencies=guard)
app.include_router(eval_cases.router, dependencies=guard)
app.include_router(eval_datasets.router, dependencies=guard)
app.include_router(eval_evaluators.router, dependencies=guard)
app.include_router(eval_experiments.router, dependencies=guard)
app.include_router(observe.router, dependencies=guard)
app.include_router(diagnosis.router, dependencies=guard)
app.include_router(feedback.router, dependencies=guard)
app.include_router(tickets.router, dependencies=guard)
app.include_router(knowledge.router, dependencies=guard)
app.include_router(knowledge.assets_router)
app.include_router(knowledge_admin.router, dependencies=guard)
app.include_router(rag_admin.router, dependencies=guard)
app.include_router(products.router)
app.include_router(settings_api.router, dependencies=guard)
app.include_router(resources.router, dependencies=guard)
app.include_router(release.router, dependencies=guard)
app.include_router(integrations.router, dependencies=guard)
# 看板：三个端点各自按角色判定，不走功能权限（客服没有 overview 编辑权也能看自己的）
app.include_router(stats.router)
app.include_router(showcase.router)


@app.get("/api/health")
def health():
    return {"ok": True, "app": settings.app_name, "version": settings.version}
