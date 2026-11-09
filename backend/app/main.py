from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import (
    auth,
    chat,
    conversations,
    demo,
    observe,
    products,
    settings as settings_api,
    tickets,
)
from .config import settings
from .db import ensure_schema
from .seed import seed_if_empty


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    seed_if_empty()
    yield


app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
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
app.include_router(observe.router)
app.include_router(tickets.router)
app.include_router(products.router)
app.include_router(settings_api.router)
app.include_router(demo.router)


@app.get("/api/health")
def health():
    return {"ok": True, "app": settings.app_name}
