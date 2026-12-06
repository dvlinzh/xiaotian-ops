from __future__ import annotations

import pytest

from app.models import KnowledgeDoc, KnowledgeSnapshot, utcnow
from app.services import knowledge_admin as admin


def _doc(**kwargs) -> KnowledgeDoc:
    payload = {
        "doc_no": "TZ-TEST-900",
        "title": "测试制度",
        "category": "general",
        "version": "v1.0",
        "status": "offline",
        "content": "正文",
        "summary": "摘要",
    }
    payload.update(kwargs)
    return KnowledgeDoc(**payload)


def test_offline_returns_doc_to_draft(db):
    doc = _doc(status="published", published_at=utcnow())
    db.add(doc)
    db.commit()

    downed = admin.offline(db, doc)

    assert downed.status == "draft"
    assert admin.status_label(downed.status) == "未上架"
    assert downed.version == "v1.0"
    assert downed.published_at is not None
    assert admin.is_answerable(downed) is False
    snapshot = db.query(KnowledgeSnapshot).filter_by(doc_id=doc.id, reason="offline").count()
    assert snapshot == 1


def test_draft_can_be_published_again_after_offline(db):
    doc = _doc(status="published", published_at=utcnow())
    db.add(doc)
    db.commit()

    admin.offline(db, doc)
    restored = admin.publish(db, doc)

    assert restored.status == "published"
    assert restored.archived_at is None
    assert admin.is_answerable(restored) is True


def test_publish_rejects_non_draft(db):
    doc = _doc(status="published")
    db.add(doc)
    db.commit()

    with pytest.raises(ValueError):
        admin.publish(db, doc)


def test_publish_blocks_two_versions_in_shelf(db):
    old = _doc(status="draft", version="v1.0")
    new = _doc(status="published", version="v2.0")
    db.add_all([old, new])
    db.commit()

    with pytest.raises(ValueError, match="不能两版同时上架"):
        admin.publish(db, old)


def test_save_draft_edits_draft_in_place(db):
    doc = _doc(status="draft", version="v1.0")
    db.add(doc)
    db.commit()

    saved = admin.save_draft(
        db,
        doc,
        title="测试制度",
        version="v1.0",
        change_note="修改退款时限",
        content="新正文",
        summary="",
        effective_from=None,
        effective_to=None,
        supplier="",
        category="general",
    )

    assert saved.id == doc.id
    assert saved.status == "draft"
    assert saved.content == "新正文"
