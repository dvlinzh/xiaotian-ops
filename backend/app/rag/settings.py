"""检索、切片的默认参数与读写。"""

from __future__ import annotations

import re
from contextvars import ContextVar

from sqlalchemy.orm import Session

from ..models import (
    RagChunk,
    RagChunkVersion,
    RagIndexVersion,
    RagRetrievalVersion,
    RagSetting,
    utcnow,
)

# 运行期覆盖：评测跑「草稿检索版本」时在本线程内生效，不写库、不影响线上请求。
_RETRIEVAL_OVERRIDE: ContextVar[dict | None] = ContextVar(
    "rag_retrieval_override", default=None
)

# 运行期覆盖：评测跑「候选索引版本」时只读那一版切片，不切线上。
_INDEX_OVERRIDE: ContextVar[int | None] = ContextVar(
    "rag_index_override", default=None
)


def set_retrieval_override(values: dict | None) -> None:
    _RETRIEVAL_OVERRIDE.set(dict(values or {}) or None)


def clear_retrieval_override() -> None:
    _RETRIEVAL_OVERRIDE.set(None)


def set_index_override(version_id: int | None) -> None:
    _INDEX_OVERRIDE.set(int(version_id) if version_id else None)


def get_index_override() -> int | None:
    return _INDEX_OVERRIDE.get()


def clear_index_override() -> None:
    _INDEX_OVERRIDE.set(None)

DEFAULTS: dict = {
    "chunk_method": "hierarchical",
    "hierarchy_max_chars": 900,
    "hierarchy_min_chars": 120,
    "hierarchy_heading_level": 3,
    "fixed_chunk_size": 500,
    "fixed_overlap": 80,
    "other_rules": "",
    "keyword_top_n": 30,
    "semantic_top_n": 30,
    "final_top_k": 5,
    "semantic_engine": "llm",
}

CHUNK_FIELDS = (
    "chunk_method",
    "hierarchy_max_chars",
    "hierarchy_min_chars",
    "hierarchy_heading_level",
    "fixed_chunk_size",
    "fixed_overlap",
    "other_rules",
)
RETRIEVAL_FIELDS = ("keyword_top_n", "semantic_top_n", "final_top_k", "semantic_engine")

# 检索参数 / 切片方案历史只留最近 5 个上线过的版本
RETRIEVAL_HISTORY_LIMIT = 5
CHUNK_HISTORY_LIMIT = 5
# 索引版本历史同样只留 5 个；删历史时连同该版切片一起清掉。
INDEX_HISTORY_LIMIT = 5

SEMANTIC_ENGINES = {
    "llm": "大模型改写 + BM25（失败降级本地同义词）",
    "local": "本地向量",
}

CHUNK_METHODS = {
    "hierarchical": "按层级切分",
    "fixed": "按固定长度切分",
}

EMBEDDING_INFO = {
    "kind": "local-hash-v1",
    "label": "本地语义向量",
    "dim": 384,
    "note": "字符 n-gram 哈希向量 + 同义词扩展；不依赖外部模型，换机可跑。",
}

RANGES: dict[str, tuple[int, int]] = {
    "hierarchy_max_chars": (200, 4000),
    "hierarchy_min_chars": (0, 1000),
    "hierarchy_heading_level": (1, 6),
    "fixed_chunk_size": (100, 4000),
    "fixed_overlap": (0, 2000),
    "keyword_top_n": (1, 100),
    "semantic_top_n": (1, 100),
    "final_top_k": (1, 20),
}


def _row(db: Session) -> RagSetting | None:
    return db.get(RagSetting, 1)


def load(db: Session) -> dict:
    """返回生效参数：表里有值用表，没有用默认值；评测跑草稿版本时按线程覆盖。"""
    cfg = dict(DEFAULTS)
    row = _row(db)
    if row is not None:
        for field in DEFAULTS:
            value = getattr(row, field, None)
            if value is not None:
                cfg[field] = value
    override = _RETRIEVAL_OVERRIDE.get()
    if override:
        for field in RETRIEVAL_FIELDS:
            if override.get(field) is not None:
                cfg[field] = override[field]
    return cfg


def save(db: Session, payload: dict, *, user_id: int | None = None) -> tuple[dict, bool]:
    """保存参数；返回 (生效配置, 切片设置是否变化)。

    检索参数与切片方案各自记版本：只有本组字段真的变了才 +1，
    这样开发者后台能分别显示「第几版、什么时候改的」。
    """
    before = load(db)
    cleaned = _validate(payload, before)
    changed = {key for key, value in cleaned.items() if before.get(key) != value}
    row = _row(db)
    if row is None:
        row = RagSetting(id=1)
        db.add(row)
    for key, value in cleaned.items():
        setattr(row, key, value)
    now = utcnow()
    if any(key in RETRIEVAL_FIELDS for key in changed):
        row.retrieval_version = int(row.retrieval_version or 0) + 1
        row.retrieval_updated_at = now
    if any(key in CHUNK_FIELDS for key in changed):
        row.chunk_version = int(row.chunk_version or 0) + 1
        row.chunk_updated_at = now
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    after = load(db)
    chunk_changed = any(before[field] != after[field] for field in CHUNK_FIELDS)
    return after, chunk_changed


def _validate(payload: dict, before: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("参数格式不对")
    cleaned: dict = {}
    for field in DEFAULTS:
        if field not in payload:
            continue
        value = payload.get(field)
        if field == "chunk_method":
            method = str(value or "").strip()
            if method not in CHUNK_METHODS:
                raise ValueError("切片方式只能是 hierarchy 或 fixed")
            cleaned[field] = method
            continue
        if field == "semantic_engine":
            engine = str(value or "").strip()
            if engine not in SEMANTIC_ENGINES:
                raise ValueError("语义通道只能是 llm 或 local")
            cleaned[field] = engine
            continue
        if field == "other_rules":
            text = str(value or "").strip()
            if len(text) > 500:
                raise ValueError("其他切片规则不能超过 500 字")
            cleaned[field] = text
            continue
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} 必须是整数") from exc
        low, high = RANGES[field]
        if not low <= number <= high:
            raise ValueError(f"{field} 必须在 {low} 到 {high} 之间")
        cleaned[field] = number

    merged = {**before, **cleaned}
    if merged["hierarchy_min_chars"] > merged["hierarchy_max_chars"]:
        raise ValueError("最小片段长度不能大于最大片段长度")
    if merged["fixed_overlap"] >= merged["fixed_chunk_size"]:
        raise ValueError("两端重复长度必须小于每段长度")
    return cleaned


def merge_chunk_config(base: dict, payload: dict) -> dict:
    """试跑用：校验并合并切片参数，但不写库。"""
    cleaned = _validate(payload, base)
    return {**base, **cleaned}


def chunk_config(cfg: dict) -> dict:
    return {field: cfg[field] for field in CHUNK_FIELDS}


def retrieval_config(cfg: dict) -> dict:
    return {field: cfg[field] for field in RETRIEVAL_FIELDS}


def serialize(cfg: dict) -> dict:
    return {
        **{field: cfg[field] for field in DEFAULTS},
        "chunk_methods": [
            {"key": key, "label": label} for key, label in CHUNK_METHODS.items()
        ],
        "semantic_engines": [
            {"key": key, "label": label} for key, label in SEMANTIC_ENGINES.items()
        ],
        "embedding": dict(EMBEDDING_INFO),
    }


def meta(db: Session) -> dict:
    """两组配置各自的版本与最后修改时间；0 / 空 = 还没在后台改过，跑代码默认值。"""
    row = _row(db)
    if row is None:
        return {
            "retrieval_version": 0,
            "chunk_version": 0,
            "index_version": 0,
            "retrieval_updated_at": "",
            "chunk_updated_at": "",
            "index_updated_at": "",
        }
    return {
        "retrieval_version": int(row.retrieval_version or 0),
        "chunk_version": int(row.chunk_version or 0),
        "index_version": int(row.index_version or 0),
        "retrieval_updated_at": row.retrieval_updated_at.isoformat()
        if row.retrieval_updated_at
        else "",
        "chunk_updated_at": row.chunk_updated_at.isoformat()
        if row.chunk_updated_at
        else "",
        "index_updated_at": row.index_updated_at.isoformat()
        if row.index_updated_at
        else "",
    }


def describe_chunk_config(cfg: dict) -> str:
    """任务详情里用一句人话说明本次按什么规则切。"""
    if cfg.get("chunk_method") == "fixed":
        text = f"固定长度 {cfg['fixed_chunk_size']} 字，重复 {cfg['fixed_overlap']} 字"
    else:
        text = (
            f"层级切分，最大 {cfg['hierarchy_max_chars']} 字、最小 "
            f"{cfg['hierarchy_min_chars']} 字，切到 {cfg['hierarchy_heading_level']} 级标题"
        )
    rules = str(cfg.get("other_rules") or "").strip()
    return f"{text}；其他规则：{rules}" if rules else text


def parse_other_rules(rules: str) -> dict:
    """把自然语言规则落成开关；不认识的说法保留在备注里，不假装生效。"""
    text = re.sub(r"\s+", "", rules or "")
    protect_tables = True
    protect_images = True
    notes: list[str] = []
    if text:
        if re.search(r"(允许|可以|需要|按).{0,6}(切|拆).{0,4}表格", text):
            protect_tables = False
        if re.search(r"(允许|可以|需要|按).{0,6}(切|拆).{0,4}图片", text):
            protect_images = False
        if "表格" in text:
            notes.append("表格整块保留" if protect_tables else "表格允许切分")
        if "图片" in text:
            notes.append("图片整块保留" if protect_images else "图片允许切分")
        if "段落" in text:
            notes.append("优先按段落切")
    return {
        "protect_tables": protect_tables,
        "protect_images": protect_images,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# 检索参数版本：草稿只有一个（覆盖保存），发布后转在线，旧在线转历史
# ---------------------------------------------------------------------------


def _version_out(row: RagRetrievalVersion) -> dict:
    """版本对外结构：不暴露自增号当版本号，调用方按 id 引用、按时间展示。"""
    return {
        "id": row.id,
        "params": dict(row.params or {}),
        "status": row.status or "draft",
        "note": row.note or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "published_at": row.published_at.isoformat() if row.published_at else None,
    }


def ensure_retrieval_baseline(db: Session) -> None:
    """表空时把当前生效参数存成在线版本，历史从这一刻开始积累。"""
    if db.query(RagRetrievalVersion).count() > 0:
        return
    now = utcnow()
    db.add(
        RagRetrievalVersion(
            params=retrieval_config(load(db)),
            status="online",
            note="当前生效配置",
            created_at=now,
            updated_at=now,
            published_at=now,
        )
    )
    db.commit()


def list_retrieval_versions(db: Session) -> dict:
    ensure_retrieval_baseline(db)
    rows = (
        db.query(RagRetrievalVersion)
        .order_by(RagRetrievalVersion.id.desc())
        .all()
    )
    draft = next((row for row in rows if row.status == "draft"), None)
    online = next((row for row in rows if row.status == "online"), None)
    # 历史只返回上线过的版本，按最近上线时间倒序，最多 5 个
    live = [row for row in rows if row.status != "archived"]
    history = sorted(
        (row for row in rows if row.status == "archived"),
        key=lambda row: (row.published_at or row.updated_at or row.created_at),
        reverse=True,
    )[:RETRIEVAL_HISTORY_LIMIT]
    return {
        "versions": [_version_out(row) for row in [*live, *history]],
        "draft_id": draft.id if draft else None,
        "online_id": online.id if online else None,
    }


def save_retrieval_draft(
    db: Session, payload: dict, *, user_name: str = "", note: str = ""
) -> dict:
    """保存草稿：唯一草稿覆盖写，不碰线上参数。"""
    ensure_retrieval_baseline(db)
    before = load(db)
    cleaned = _validate(payload, before)
    values = {field: cleaned[field] for field in RETRIEVAL_FIELDS if field in cleaned}
    if not values:
        raise ValueError("没有可保存的检索参数")
    draft = (
        db.query(RagRetrievalVersion)
        .filter(RagRetrievalVersion.status == "draft")
        .order_by(RagRetrievalVersion.id.desc())
        .first()
    )
    if draft is None:
        draft = RagRetrievalVersion(status="draft", created_by=user_name)
        db.add(draft)
        draft.params = dict(values)
    else:
        merged = dict(draft.params or {})
        merged.update(values)
        draft.params = merged
    draft.note = note
    draft.updated_at = utcnow()
    db.commit()
    db.refresh(draft)
    return _version_out(draft)


def _prune_retrieval_history(
    db: Session, keep: int = RETRIEVAL_HISTORY_LIMIT
) -> None:
    """历史只留最近 keep 个上线过的版本，多出来的从库里删掉。"""
    rows = (
        db.query(RagRetrievalVersion)
        .filter(RagRetrievalVersion.status == "archived")
        .order_by(
            RagRetrievalVersion.published_at.desc(),
            RagRetrievalVersion.id.desc(),
        )
        .all()
    )
    for row in rows[keep:]:
        db.delete(row)


def publish_retrieval_draft(db: Session, *, user_id: int | None = None) -> dict:
    """发布草稿：写入线上参数，原在线版本转历史。"""
    ensure_retrieval_baseline(db)
    draft = (
        db.query(RagRetrievalVersion)
        .filter(RagRetrievalVersion.status == "draft")
        .order_by(RagRetrievalVersion.id.desc())
        .first()
    )
    if draft is None:
        raise ValueError("还没有草稿版本")
    cfg, _chunk_changed = save(db, dict(draft.params or {}), user_id=user_id)
    now = utcnow()
    for row in (
        db.query(RagRetrievalVersion)
        .filter(RagRetrievalVersion.status == "online")
        .all()
    ):
        row.status = "archived"
    draft.status = "online"
    draft.published_at = now
    draft.params = retrieval_config(cfg)
    db.flush()
    _prune_retrieval_history(db)
    db.commit()
    db.refresh(draft)
    return _version_out(draft)


def retrieval_params_of(db: Session, version_id: int) -> dict:
    """按版本 id 取参数（评测选 B 版本用）；不存在或不是可跑版本就报错。"""
    row = db.get(RagRetrievalVersion, version_id)
    if row is None:
        raise ValueError("检索参数版本不存在")
    params = {field: (row.params or {}).get(field) for field in RETRIEVAL_FIELDS}
    # 草稿只存改过的字段，缺的按当前线上值补全，才能直接拿去跑评测。
    if any(value is None for value in params.values()):
        current = load(db)
        params = {
            field: params[field] if params[field] is not None else current[field]
            for field in RETRIEVAL_FIELDS
        }
    return params


# ---------------------------------------------------------------------------
# 切片方案版本：与检索参数同一套草稿 / 在线 / 历史
# ---------------------------------------------------------------------------


def chunk_values(db: Session) -> dict:
    """当前生效的切片参数快照。"""
    return chunk_config(load(db))


def _chunk_out(row: RagChunkVersion) -> dict:
    return _version_out(row)


def ensure_chunk_baseline(db: Session) -> None:
    if db.query(RagChunkVersion).count() > 0:
        return
    now = utcnow()
    db.add(
        RagChunkVersion(
            params=chunk_values(db),
            status="online",
            note="当前生效配置",
            created_at=now,
            updated_at=now,
            published_at=now,
        )
    )
    db.commit()


def list_chunk_versions(db: Session) -> dict:
    ensure_chunk_baseline(db)
    rows = db.query(RagChunkVersion).order_by(RagChunkVersion.id.desc()).all()
    draft = next((row for row in rows if row.status == "draft"), None)
    online = next((row for row in rows if row.status == "online"), None)
    # 历史只返回上线过的版本，按最近上线时间倒序，最多 5 个
    live = [row for row in rows if row.status != "archived"]
    history = sorted(
        (row for row in rows if row.status == "archived"),
        key=lambda row: (row.published_at or row.updated_at or row.created_at),
        reverse=True,
    )[:CHUNK_HISTORY_LIMIT]
    return {
        "versions": [_chunk_out(row) for row in [*live, *history]],
        "draft_id": draft.id if draft else None,
        "online_id": online.id if online else None,
    }


def save_chunk_draft(
    db: Session, payload: dict, *, user_name: str = "", note: str = ""
) -> dict:
    """保存切片草稿：唯一草稿覆盖写，不碰线上参数，也不重建索引。"""
    ensure_chunk_baseline(db)
    before = load(db)
    cleaned = _validate(payload, before)
    values = {field: cleaned[field] for field in CHUNK_FIELDS if field in cleaned}
    if not values:
        raise ValueError("没有可保存的切片参数")
    draft = (
        db.query(RagChunkVersion)
        .filter(RagChunkVersion.status == "draft")
        .order_by(RagChunkVersion.id.desc())
        .first()
    )
    if draft is None:
        draft = RagChunkVersion(status="draft", created_by=user_name)
        db.add(draft)
        draft.params = dict(values)
    else:
        merged = dict(draft.params or {})
        merged.update(values)
        draft.params = merged
    # 草稿是按当前线上参数补全的完整快照，缺的字段用线上值兜底
    full = chunk_values(db)
    full.update(draft.params or {})
    draft.params = full
    draft.note = note
    draft.updated_at = utcnow()
    db.commit()
    db.refresh(draft)
    return _chunk_out(draft)


def _prune_chunk_history(
    db: Session, keep: int = CHUNK_HISTORY_LIMIT
) -> None:
    """历史只留最近 keep 个上线过的切片方案，多出来的从库里删掉。"""
    rows = (
        db.query(RagChunkVersion)
        .filter(RagChunkVersion.status == "archived")
        .order_by(
            RagChunkVersion.published_at.desc(),
            RagChunkVersion.id.desc(),
        )
        .all()
    )
    for row in rows[keep:]:
        db.delete(row)


def publish_chunk_draft(db: Session, *, user_id: int | None = None) -> tuple[dict, bool]:
    """发布切片草稿：写入线上参数，原在线版本进历史。返回 (配置, 切片是否变化)。"""
    ensure_chunk_baseline(db)
    draft = (
        db.query(RagChunkVersion)
        .filter(RagChunkVersion.status == "draft")
        .order_by(RagChunkVersion.id.desc())
        .first()
    )
    if draft is None:
        raise ValueError("还没有切片草稿")
    cfg, chunk_changed = save(db, dict(draft.params or {}), user_id=user_id)
    now = utcnow()
    for row in (
        db.query(RagChunkVersion)
        .filter(RagChunkVersion.status == "online")
        .all()
    ):
        row.status = "archived"
    draft.status = "online"
    draft.published_at = now
    draft.params = chunk_config(cfg)
    db.flush()
    _prune_chunk_history(db)
    db.commit()
    db.refresh(draft)
    return _chunk_out(draft), chunk_changed


# ---------------------------------------------------------------------------
# 索引版本：候选索引先建好、回归通过后再切线上
# ---------------------------------------------------------------------------


def _index_out(row: RagIndexVersion) -> dict:
    return {
        "id": row.id,
        "label": row.label or f"索引 v{row.id}",
        "chunk_version_id": row.chunk_version_id,
        "params": dict(row.params or {}),
        "status": row.status or "draft",
        "note": row.note or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "published_at": row.published_at.isoformat() if row.published_at else None,
    }


def ensure_index_baseline(db: Session) -> RagIndexVersion:
    """旧库没有索引版本时，把现有切片认成在线第 1 版；之后所有读写都带版本。

    ``rag_chunks.index_version_id`` 对旧数据是 NULL，这里一次性补上。
    """
    online = (
        db.query(RagIndexVersion)
        .filter(RagIndexVersion.status == "online")
        .order_by(RagIndexVersion.id.desc())
        .first()
    )
    if online is None:
        chunk_online = (
            db.query(RagChunkVersion)
            .filter(RagChunkVersion.status == "online")
            .order_by(RagChunkVersion.id.desc())
            .first()
        )
        now = utcnow()
        online = RagIndexVersion(
            label="当前生效索引",
            chunk_version_id=chunk_online.id if chunk_online else None,
            params=chunk_values(db),
            status="online",
            note="由已有切片自动补记",
            created_at=now,
            published_at=now,
        )
        db.add(online)
        db.flush()
    changed = (
        db.query(RagChunk)
        .filter(RagChunk.index_version_id.is_(None))
        .update({RagChunk.index_version_id: online.id}, synchronize_session=False)
    )
    row = _row(db)
    if row is not None and not row.index_version:
        row.index_version = online.id
        row.index_updated_at = row.index_updated_at or utcnow()
        changed += 1
    if changed:
        db.commit()
    db.refresh(online)
    return online


def active_index_version(db: Session) -> RagIndexVersion:
    """当前检索应该读的索引版本：运行期覆盖优先，否则在线版本。"""
    override = _INDEX_OVERRIDE.get()
    if override:
        row = db.get(RagIndexVersion, int(override))
        if row is not None:
            return row
    online = (
        db.query(RagIndexVersion)
        .filter(RagIndexVersion.status == "online")
        .order_by(RagIndexVersion.id.desc())
        .first()
    )
    return online if online is not None else ensure_index_baseline(db)


def active_index_id(db: Session) -> int:
    return active_index_version(db).id


def create_index_version(
    db: Session,
    *,
    chunk_version_id: int | None = None,
    params: dict | None = None,
    label: str = "",
    note: str = "",
    created_by: str = "",
) -> dict:
    """建一版候选索引（状态 draft），切片由重建任务写进去。"""
    row = RagIndexVersion(
        label=label or "",
        chunk_version_id=chunk_version_id,
        params=dict(params or chunk_values(db)),
        status="draft",
        note=note,
        created_by=created_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _index_out(row)


def publish_index_version(db: Session, version_id: int) -> dict:
    """把候选索引切成在线：先归档旧在线，再更新指针，最后清历史。"""
    row = db.get(RagIndexVersion, version_id)
    if row is None:
        raise ValueError("索引版本不存在")
    now = utcnow()
    for other in (
        db.query(RagIndexVersion)
        .filter(
            RagIndexVersion.status == "online",
            RagIndexVersion.id != row.id,
        )
        .all()
    ):
        other.status = "archived"
    row.status = "online"
    row.published_at = now
    setting = _row(db)
    if setting is not None:
        setting.index_version = row.id
        setting.index_updated_at = now
    db.flush()
    _prune_index_history(db)
    db.commit()
    db.refresh(row)
    return _index_out(row)


def _prune_index_history(db: Session, keep: int = INDEX_HISTORY_LIMIT) -> None:
    rows = (
        db.query(RagIndexVersion)
        .filter(RagIndexVersion.status == "archived")
        .order_by(
            RagIndexVersion.published_at.desc(),
            RagIndexVersion.id.desc(),
        )
        .all()
    )
    for row in rows[keep:]:
        db.query(RagChunk).filter(RagChunk.index_version_id == row.id).delete(
            synchronize_session=False
        )
        db.delete(row)


def list_index_versions(db: Session) -> dict:
    online = ensure_index_baseline(db)
    rows = db.query(RagIndexVersion).order_by(RagIndexVersion.id.desc()).all()
    live = [row for row in rows if row.status != "archived"]
    history = sorted(
        (row for row in rows if row.status == "archived"),
        key=lambda row: (row.published_at or row.created_at),
        reverse=True,
    )[:INDEX_HISTORY_LIMIT]
    versions = []
    for row in [*live, *history]:
        item = _index_out(row)
        item["chunk_count"] = (
            db.query(RagChunk).filter(RagChunk.index_version_id == row.id).count()
        )
        versions.append(item)
    return {
        "versions": versions,
        "online_id": online.id,
        "draft_id": next(
            (row.id for row in rows if row.status == "draft"), None
        ),
    }


def index_params_of(db: Session, version_id: int) -> dict:
    row = db.get(RagIndexVersion, version_id)
    if row is None:
        raise ValueError("索引版本不存在")
    return dict(row.params or {})

