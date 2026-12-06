from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.models import KnowledgeDoc, RagChunk, RagChunkPreview, RagSetting
from app.rag import index as rag_index
from app.rag import retrieval
from app.rag import settings as rag_settings
from app.rag.chunking import chunk_document
from app.seed import create_eval_engine


def _db():
    engine = create_eval_engine()
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    cfg = rag_settings.load(session)
    cfg["semantic_engine"] = "local"
    row = RagSetting(id=1, **rag_settings.chunk_config(cfg), **rag_settings.retrieval_config(cfg))
    session.add(row)
    session.commit()
    return session


def _doc(db, category: str) -> KnowledgeDoc:
    return (
        db.query(KnowledgeDoc)
        .filter(KnowledgeDoc.category == category, KnowledgeDoc.status == "published")
        .first()
    )


def test_hierarchical_chunk_keeps_table_intact():
    db = _db()
    doc = _doc(db, "scenic")
    cfg = {**rag_settings.load(db), "chunk_method": "hierarchical"}
    chunks = chunk_document(doc, cfg)
    table_chunks = [chunk for chunk in chunks if "退票时间" in chunk.text]
    assert table_chunks, "退票阶梯应被切出来"
    table_text = "\n".join(chunk.text for chunk in table_chunks)
    assert "出行前 24 小时以上" in table_text
    assert "出行前 2 小时内" in table_text
    assert all(chunk.char_len <= cfg["hierarchy_max_chars"] for chunk in chunks)
    db.close()


def test_fixed_chunk_length_and_chunk_metadata():
    db = _db()
    doc = _doc(db, "scenic")
    cfg = {
        **rag_settings.load(db),
        "chunk_method": "fixed",
        "fixed_chunk_size": 300,
        "fixed_overlap": 40,
    }
    chunks = chunk_document(doc, cfg)
    assert len(chunks) > 3
    assert all(chunk.char_len <= 300 for chunk in chunks)
    assert all(chunk.meta.get("method") == "fixed" for chunk in chunks)
    assert chunks[0].meta.get("offset_start") is not None
    db.close()


def test_retrieval_prefers_supplier_detail():
    db = _db()
    result = retrieval.search(db, "深圳欢乐谷夜场票能退吗")
    assert result["priority"]["rule"] == "supplier"
    assert result["results"]
    assert result["results"][0]["doc_title"].startswith("深圳欢乐谷")
    assert "专属退改" in result["results"][0]["section_path"]
    db.close()


def test_retrieval_falls_back_to_category_rule():
    db = _db()
    result = retrieval.search(db, "演出票开演前能退吗")
    assert result["priority"]["rule"] == "category"
    assert result["results"][0]["category"] == "show"
    db.close()


def test_offline_document_leaves_retrieval():
    from app.services import knowledge_admin as admin

    db = _db()
    doc = _doc(db, "scenic")
    assert retrieval.search(db, "景区门票怎么退")["results"]
    admin.offline(db, doc)
    result = retrieval.search(db, "景区门票怎么退")
    assert all(hit["doc_id"] != doc.id for hit in result["results"])
    db.close()


def test_preview_and_rebuild_jobs():
    db = _db()
    doc = _doc(db, "hotel")
    cfg = rag_settings.load(db)
    preview = rag_index.create_job(db, kind="preview", cfg=cfg, doc=doc)
    rag_index.execute_job(db, preview.id)
    db.refresh(preview)
    assert preview.status == "succeeded"
    assert preview.chunk_count > 0
    assert db.query(RagChunkPreview).filter(RagChunkPreview.job_id == preview.id).count() > 0
    assert db.query(RagChunk).filter(RagChunk.doc_id == doc.id).count() == 0

    rebuild = rag_index.create_job(db, kind="rebuild", cfg=cfg, doc=doc)
    rag_index.execute_job(db, rebuild.id)
    db.refresh(rebuild)
    assert rebuild.status == "succeeded"
    assert db.query(RagChunk).filter(RagChunk.doc_id == doc.id).count() == rebuild.chunk_count
    assert rebuild.stage_log[-1]["stage"] == "已完成"
    db.close()


def test_chunk_setting_change_is_detected():
    db = _db()
    _, changed = rag_settings.save(db, {"hierarchy_max_chars": 1000})
    assert changed is True
    _, unchanged = rag_settings.save(db, {"final_top_k": 6})
    assert unchanged is False
    db.close()


def test_act_search_knowledge_records_citations(db, monkeypatch):
    from types import SimpleNamespace

    from app.agent import toolbox as toolbox_module
    from tests.test_core_nodes import _act

    class FakeSource:
        def search(self, query, limit=5):
            del query, limit
            return [
                SimpleNamespace(
                    doc_id="kb-1",
                    doc_no="TZ-GD-001",
                    title="供应商细则",
                    version="v1.2",
                    path="TZ-GD-001",
                    section_path="二、专属退改",
                    layer="supplier",
                    text="夜场票出行前 24 小时以上可退。",
                    score=0.9,
                )
            ]

    monkeypatch.setattr(toolbox_module, "get_knowledge_source", lambda: FakeSource())
    result = _act(db, "S-cite", "search_knowledge", {"query": "夜场票能退吗"})
    assert result["tool_result"]["ok"] is True
    citations = result["tool_result"]["data"]["citations"]
    assert citations[0]["doc_no"] == "TZ-GD-001"
    assert citations[0]["version"] == "v1.2"
    assert citations[0]["section_path"] == "二、专属退改"


def test_rag_admin_api_overview_and_search(client, db, seeded):
    import json

    from app.models import User
    from app.permissions import defaults_for
    from app.seed_knowledge import seed_knowledge
    from app.security import create_access_token

    seed_knowledge(db)
    user = db.query(User).filter(User.email == "supervisor@test.local").one()
    user.permissions = json.dumps(defaults_for("supervisor"))
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user)}"}

    overview = client.get("/api/knowledge/admin/rag/overview", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["docs"], "至少有一份已发布制度"

    search = client.post(
        "/api/knowledge/admin/rag/search",
        json={"query": "退款多久到账", "semantic_engine": "local"},
        headers=headers,
    )
    assert search.status_code == 200
    body = search.json()
    assert body["results"]
    assert body["results"][0]["doc_title"] == "平台通用售前售后规则"
    assert body["results"][0]["doc_version"]
    assert body["results"][0]["section_path"]


def _wait_job(client, headers, job_id: int, timeout: float = 15.0) -> dict:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(
            f"/api/knowledge/admin/rag/jobs/{job_id}", headers=headers
        ).json()
        if body["job"]["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"任务 {job_id} 未在 {timeout}s 内结束")


def test_retrieval_history_keeps_only_latest_five(db):
    """历史版本只留最近 5 个上线过的版本，按最近上线时间倒序。"""
    published = []
    for index in range(7):
        rag_settings.save_retrieval_draft(db, {"keyword_top_n": 10 + index})
        online = rag_settings.publish_retrieval_draft(db)
        published.append(online["id"])

    data = rag_settings.list_retrieval_versions(db)
    archived = [item for item in data["versions"] if item["status"] == "archived"]
    assert len(archived) == 5
    assert [item["id"] for item in archived] == list(reversed(published[:-1]))[:5]
    assert data["online_id"] == published[-1]
    assert data["draft_id"] is None


def test_chunk_history_keeps_only_latest_five(db):
    """切片历史同样只留最近 5 个上线过的版本，按最近上线时间倒序。"""
    published = []
    for index in range(7):
        rag_settings.save_chunk_draft(db, {"hierarchy_max_chars": 800 + index})
        online, _ = rag_settings.publish_chunk_draft(db)
        published.append(online["id"])

    data = rag_settings.list_chunk_versions(db)
    archived = [item for item in data["versions"] if item["status"] == "archived"]
    assert len(archived) == 5
    assert [item["id"] for item in archived] == list(reversed(published[:-1]))[:5]
    assert data["online_id"] == published[-1]
    assert data["draft_id"] is None


def test_rag_admin_settings_preview_and_reindex(client, db, seeded):
    import json

    from app.models import User
    from app.permissions import defaults_for
    from app.seed_knowledge import seed_knowledge
    from app.security import create_access_token

    seed_knowledge(db)
    user = db.query(User).filter(User.email == "supervisor@test.local").one()
    user.permissions = json.dumps(defaults_for("supervisor"))
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user)}"}

    overview = client.get("/api/knowledge/admin/rag/overview", headers=headers).json()
    doc = overview["docs"][0]

    # 只改检索参数：不触发重建。
    saved = client.put(
        "/api/knowledge/admin/rag/settings",
        json={"keyword_top_n": 6, "semantic_top_n": 6, "final_top_k": 4},
        headers=headers,
    )
    assert saved.status_code == 200
    assert saved.json()["chunk_changed"] is False
    assert saved.json()["job"] is None

    # 试跑切片：生成预览任务，不替换线上。
    preview = client.post(
        "/api/knowledge/admin/rag/preview",
        json={
            "doc_id": doc["id"],
            "chunk": {
                "chunk_method": "fixed",
                "fixed_chunk_size": 220,
                "fixed_overlap": 20,
            },
        },
        headers=headers,
    )
    assert preview.status_code == 200
    preview_job = _wait_job(client, headers, preview.json()["job"]["id"])
    assert preview_job["job"]["status"] == "succeeded"
    assert preview_job["job"]["kind"] == "preview"
    assert preview_job["chunks"], "试跑应返回预览切片"
    assert preview_job["doc"]["content"], "试跑应带回制度原文"

    # 重建当前制度：写入线上索引，随后可分片查看。
    reindex = client.post(
        "/api/knowledge/admin/rag/reindex",
        json={"doc_id": doc["id"]},
        headers=headers,
    )
    assert reindex.status_code == 200
    rebuild_job = _wait_job(client, headers, reindex.json()["job"]["id"])
    assert rebuild_job["job"]["status"] == "succeeded"
    assert rebuild_job["job"]["chunk_count"] > 0

    chunks = client.get(
        f"/api/knowledge/admin/rag/docs/{doc['id']}/chunks", headers=headers
    ).json()
    assert chunks["fresh"] is True
    assert chunks["chunks"]
    assert chunks["chunks"][0]["section_path"]


