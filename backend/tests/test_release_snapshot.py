"""发布快照与回滚：存快照、密钥不落快照、回滚、自动存档、权限。

全部用内存 SQLite 与本地接口，不调模型、不联网。
"""

from __future__ import annotations

from app.models import LLMNodeConfig, ReleaseSnapshot
from app.services.settings import get_setting, set_setting


def _auth(client, email, password="demo1234"):
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_snapshot(client, headers, name="发布快照", note="备注"):
    """调接口存一份快照，返回接口返回的快照字典。"""
    response = client.post(
        "/api/admin/releases", headers=headers, json={"name": name, "note": note}
    )
    assert response.status_code == 200, response.text
    return response.json()["snapshot"]


def _content(client, headers, snapshot_id):
    """取快照详情里的配置内容。"""
    response = client.get(f"/api/admin/releases/{snapshot_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["snapshot"]["content"]


def test_capture_snapshot_records_current_config(client, db, seeded):
    """存快照：当前 app_settings 与节点覆盖值都进快照，版本号是 v1。"""
    set_setting(db, "llm_model", "snapshot-model")
    db.add(LLMNodeConfig(node_id="safety", temperature=0.2))
    db.commit()

    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="发布 A", note="上线前存档")

    assert snapshot["version"] == "v1", f"第一条快照的版本号应是 v1，实际是 {snapshot['version']}"
    assert snapshot["name"] == "发布 A", "快照名称应原样返回"
    assert snapshot["note"] == "上线前存档", "快照备注应原样返回"
    assert snapshot["rollback_of"] is None, "手动存的快照不应有 rollback_of"
    assert snapshot["created_by_name"] == "林主管", "快照应记下操作人名字"
    assert snapshot["settings_count"] == 1, f"快照里应有 1 项配置，实际 {snapshot['settings_count']}"
    assert snapshot["nodes_count"] == 1, f"快照里应有 1 个节点，实际 {snapshot['nodes_count']}"

    content = _content(client, headers, snapshot["id"])
    assert content["app_settings"]["llm_model"] == "snapshot-model", "快照应存下当时的 llm_model"
    assert content["llm_nodes"]["safety"]["temperature"] == 0.2, "快照应存下 safety 节点的温度覆盖值"
    assert content["llm_nodes"]["safety"]["model"] is None, "没设的节点字段应存成 None"

    current = client.get("/api/admin/releases/current", headers=headers)
    assert current.status_code == 200, current.text
    assert current.json()["content"] == content, "当前配置接口应与快照内容一致"


def test_api_key_never_enters_snapshot(client, db, seeded):
    """API Key 不进快照。"""
    set_setting(db, "llm_api_key_encrypted", "fake-encrypted-key")
    db.commit()

    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="带密钥的发布")

    content = _content(client, headers, snapshot["id"])
    assert (
        "llm_api_key_encrypted" not in content["app_settings"]
    ), "密钥不能出现在快照的 app_settings 里"
    assert "fake-encrypted-key" not in str(content), "密钥明文不能出现在快照内容里"

    current = client.get("/api/admin/releases/current", headers=headers).json()
    assert (
        "llm_api_key_encrypted" not in current["content"]["app_settings"]
    ), "密钥不能出现在当前配置接口里"


def test_rollback_restores_settings_and_node_overrides(client, db, seeded):
    """回滚：配置与节点覆盖值都回到快照时的样子，并报出改动项。"""
    set_setting(db, "llm_model", "snapshot-model")
    db.add(LLMNodeConfig(node_id="safety", temperature=0.2))
    db.commit()

    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="发布 B")

    # 改配置：改成另一套值
    set_setting(db, "llm_model", "changed-model")
    db.get(LLMNodeConfig, "safety").temperature = 0.9
    db.commit()
    assert get_setting(db, "llm_model") == "changed-model", "改配置没生效"

    response = client.post(
        f"/api/admin/releases/{snapshot['id']}/rollback", headers=headers
    )
    assert response.status_code == 200, response.text
    rollback = response.json()["rollback"]
    assert rollback["restored_from"] == "v1", "回滚应说明是从哪一版还原的"
    assert "llm_model" in rollback["changed_settings"], "改过的 llm_model 应出现在改动项里"
    assert "safety" in rollback["changed_nodes"], "改过的 safety 节点应出现在改动项里"

    assert get_setting(db, "llm_model") == "snapshot-model", "llm_model 应回滚到快照时的值"
    assert db.get(LLMNodeConfig, "safety").temperature == 0.2, "节点温度应回滚到快照时的值"


def test_rollback_creates_safety_snapshot(client, db, seeded):
    """回滚前自动存一份「回滚前自动存档」，它的 rollback_of 指向被回滚的那一版。"""
    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="发布 C")

    response = client.post(
        f"/api/admin/releases/{snapshot['id']}/rollback", headers=headers
    )
    assert response.status_code == 200, response.text
    safety_id = response.json()["rollback"]["safety_snapshot_id"]

    listing = client.get("/api/admin/releases", headers=headers)
    assert listing.status_code == 200, listing.text
    snapshots = listing.json()["snapshots"]
    assert len(snapshots) == 2, f"回滚后应有两份快照，实际 {len(snapshots)}"

    safety = next(item for item in snapshots if item["id"] == safety_id)
    assert safety["rollback_of"] == snapshot["id"], "自动存档的 rollback_of 应指向被回滚的那一版"
    assert safety["name"].startswith("回滚前自动存档"), f"自动存档的名字应以「回滚前自动存档」开头，实际是 {safety['name']}"
    # 列表按时间倒序：自动存档是新的一条，排在最前
    assert snapshots[0]["id"] == safety_id, "列表应按创建时间倒序"


def test_rollback_leaves_api_key_untouched(client, db, seeded):
    """回滚不碰密钥：快照里没有密钥，回滚后密钥原样还在。"""
    set_setting(db, "llm_api_key_encrypted", "keep-me")
    set_setting(db, "llm_model", "snapshot-model")
    db.commit()

    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="发布 D")

    set_setting(db, "llm_model", "changed-model")
    db.commit()

    response = client.post(
        f"/api/admin/releases/{snapshot['id']}/rollback", headers=headers
    )
    assert response.status_code == 200, response.text
    assert (
        get_setting(db, "llm_api_key_encrypted") == "keep-me"
    ), "回滚不应改动 API Key"
    assert get_setting(db, "llm_model") == "snapshot-model", "回滚应还原 llm_model"


def test_rollback_clears_node_override_row(client, db, seeded):
    """快照时节点没有覆盖，之后加的覆盖会被回滚清掉（表里的这行被删掉）。"""
    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="发布 E")
    assert db.get(LLMNodeConfig, "safety") is None, "存快照时 safety 节点不应有覆盖行"

    db.add(LLMNodeConfig(node_id="safety", temperature=0.5))
    db.commit()
    assert db.get(LLMNodeConfig, "safety") is not None, "覆盖行没写进去"

    response = client.post(
        f"/api/admin/releases/{snapshot['id']}/rollback", headers=headers
    )
    assert response.status_code == 200, response.text
    assert "safety" in response.json()["rollback"]["changed_nodes"], "被清掉的节点应出现在改动项里"
    assert db.get(LLMNodeConfig, "safety") is None, "回滚后 safety 节点的覆盖行应被删掉"


def test_release_endpoints_require_supervisor(client, db, seeded):
    """未登录 401，客服角色 403。"""
    assert client.get("/api/admin/releases").status_code == 401, "未登录不能看快照列表"
    assert client.get("/api/admin/releases/current").status_code == 401, "未登录不能看当前配置"
    assert (
        client.post("/api/admin/releases", json={"name": "匿名发布"}).status_code
        == 401
    ), "未登录不能存快照"
    assert client.get("/api/admin/releases/1").status_code == 401, "未登录不能看快照详情"
    assert (
        client.post("/api/admin/releases/1/rollback").status_code == 401
    ), "未登录不能回滚"
    assert client.delete("/api/admin/releases/1").status_code == 401, "未登录不能删快照"

    supervisor = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, supervisor, name="发布 F")

    agent = _auth(client, "agent@test.local")
    assert client.get("/api/admin/releases", headers=agent).status_code == 403, "客服不能看快照列表"
    assert (
        client.get("/api/admin/releases/current", headers=agent).status_code == 403
    ), "客服不能看当前配置"
    assert (
        client.post("/api/admin/releases", headers=agent, json={"name": "客服发布"}).status_code
        == 403
    ), "客服不能存快照"
    assert (
        client.get(f"/api/admin/releases/{snapshot['id']}", headers=agent).status_code
        == 403
    ), "客服不能看快照详情"
    assert (
        client.post(f"/api/admin/releases/{snapshot['id']}/rollback", headers=agent).status_code
        == 403
    ), "客服不能回滚"
    assert (
        client.delete(f"/api/admin/releases/{snapshot['id']}", headers=agent).status_code
        == 403
    ), "客服不能删快照"


def test_missing_snapshot_returns_404(client, seeded):
    """快照不存在：详情与回滚都返回 404。"""
    headers = _auth(client, "supervisor@test.local")

    detail = client.get("/api/admin/releases/9999", headers=headers)
    assert detail.status_code == 404, "查看不存在的快照应返回 404"
    assert "快照不存在" in detail.json()["detail"], "404 的提示应说明快照不存在"

    rollback = client.post("/api/admin/releases/9999/rollback", headers=headers)
    assert rollback.status_code == 404, "回滚不存在的快照应返回 404"
    assert "快照不存在" in rollback.json()["detail"], "404 的提示应说明快照不存在"

    delete = client.delete("/api/admin/releases/9999", headers=headers)
    assert delete.status_code == 404, "删除不存在的快照应返回 404"


def test_version_number_keeps_growing_after_deletion(client, db, seeded):
    """版本号按已有最大版本号递增：删掉中间的快照后也不会重号。"""
    headers = _auth(client, "supervisor@test.local")
    first = _create_snapshot(client, headers, name="第一版")
    second = _create_snapshot(client, headers, name="第二版")
    assert (first["version"], second["version"]) == ("v1", "v2"), "版本号应依次递增"

    deleted = client.delete(f"/api/admin/releases/{first['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] == 1, "删除应回报删除条数"

    third = _create_snapshot(client, headers, name="第三版")
    assert third["version"] == "v3", f"删过快照后版本号不能重号，实际 {third['version']}"


def test_delete_snapshot_clears_rollback_refs(client, db, seeded):
    """删掉被自动存档指向的快照后，存档不再指向它。"""
    headers = _auth(client, "supervisor@test.local")
    first = _create_snapshot(client, headers, name="回滚目标")
    _create_snapshot(client, headers, name="要回滚的")
    client.post(f"/api/admin/releases/{first['id']}/rollback", headers=headers)

    db.expire_all()
    archived = db.query(ReleaseSnapshot).filter(ReleaseSnapshot.rollback_of.isnot(None)).all()
    assert archived, "回滚应留下带 rollback_of 的自动存档"
    target_id = archived[0].rollback_of

    client.delete(f"/api/admin/releases/{target_id}", headers=headers)

    db.expire_all()
    refs = db.query(ReleaseSnapshot).filter(ReleaseSnapshot.rollback_of == target_id).count()
    assert refs == 0, "删掉快照后，其他快照不应再指向它"


def test_legacy_node_rows_stay_out_of_snapshot(client, db, seeded):
    """旧主链遗留的节点行不进快照：运行时根本不读它，回滚也认不了。"""
    db.add(LLMNodeConfig(node_id="planner", temperature=0.3))
    db.commit()

    headers = _auth(client, "supervisor@test.local")
    snapshot = _create_snapshot(client, headers, name="带旧节点的快照")

    content = _content(client, headers, snapshot["id"])
    assert "planner" not in content["llm_nodes"], "旧节点行不该进快照"
    assert snapshot["nodes_count"] == 0, f"节点数应为 0，实际 {snapshot['nodes_count']}"
