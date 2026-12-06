"""发布快照与回滚：存快照、密钥不落快照、回滚、自动存档。

发布管理已经收口到 /api/release，快照的写入与回滚走 services.releases，
这里直接测服务层，不依赖已经下线的旧 /api/admin/releases 写接口。
"""

from __future__ import annotations

from app.models import LLMNodeConfig, ReleaseSnapshot
from app.services.releases import capture, current_content, restore
from app.services.settings import get_setting, set_setting


def test_capture_snapshot_records_current_config(db, seeded):
    """存快照：当前 app_settings 与节点覆盖值都进快照，版本号是 v1。"""
    set_setting(db, "llm_model", "snapshot-model")
    db.add(LLMNodeConfig(node_id="safety", temperature=0.2))
    db.commit()

    snapshot = capture(db, name="发布 A", note="上线前存档", user=seeded.supervisor)
    db.commit()

    assert snapshot.version == "v1", f"第一条快照的版本号应是 v1，实际是 {snapshot.version}"
    assert snapshot.name == "发布 A", "快照名称应原样返回"
    assert snapshot.note == "上线前存档", "快照备注应原样返回"
    assert snapshot.rollback_of is None, "手动存的快照不应有 rollback_of"
    assert snapshot.created_by_name == "林主管", "快照应记下操作人名字"

    content = snapshot.content
    assert content["app_settings"]["llm_model"] == "snapshot-model", "快照应存下当时的 llm_model"
    assert content["llm_nodes"]["safety"]["temperature"] == 0.2, "快照应存下 safety 节点的温度覆盖值"
    assert content["llm_nodes"]["safety"]["model"] is None, "没设的节点字段应存成 None"
    assert current_content(db) == content, "当前配置应与刚存的快照内容一致"


def test_api_key_never_enters_snapshot(db, seeded):
    """API Key 不进快照。"""
    set_setting(db, "llm_api_key_encrypted", "fake-encrypted-key")
    db.commit()

    snapshot = capture(db, name="带密钥的发布", user=seeded.supervisor)
    db.commit()

    content = snapshot.content
    assert (
        "llm_api_key_encrypted" not in content["app_settings"]
    ), "密钥不能出现在快照的 app_settings 里"
    assert "fake-encrypted-key" not in str(content), "密钥明文不能出现在快照内容里"
    assert (
        "llm_api_key_encrypted" not in current_content(db)["app_settings"]
    ), "密钥不能出现在当前配置里"


def test_rollback_restores_settings_and_node_overrides(db, seeded):
    """回滚：配置与节点覆盖值都回到快照时的样子，并报出改动项。"""
    set_setting(db, "llm_model", "snapshot-model")
    db.add(LLMNodeConfig(node_id="safety", temperature=0.2))
    db.commit()

    snapshot = capture(db, name="发布 B", user=seeded.supervisor)
    db.commit()

    set_setting(db, "llm_model", "changed-model")
    db.get(LLMNodeConfig, "safety").temperature = 0.9
    db.commit()
    assert get_setting(db, "llm_model") == "changed-model", "改配置没生效"

    rollback = restore(db, snapshot, seeded.supervisor)
    assert rollback["restored_from"] == "v1", "回滚应说明是从哪一版还原的"
    assert "llm_model" in rollback["changed_settings"], "改过的 llm_model 应出现在改动项里"
    assert "safety" in rollback["changed_nodes"], "改过的 safety 节点应出现在改动项里"

    assert get_setting(db, "llm_model") == "snapshot-model", "llm_model 应回滚到快照时的值"
    assert db.get(LLMNodeConfig, "safety").temperature == 0.2, "节点温度应回滚到快照时的值"


def test_rollback_creates_safety_snapshot(db, seeded):
    """回滚前自动存一份「回滚前自动存档」，它的 rollback_of 指向被回滚的那一版。"""
    snapshot = capture(db, name="发布 C", user=seeded.supervisor)
    db.commit()

    rollback = restore(db, snapshot, seeded.supervisor)
    safety = db.get(ReleaseSnapshot, rollback["safety_snapshot_id"])
    db.expire_all()

    assert safety is not None, "回滚应留下自动存档"
    assert safety.rollback_of == snapshot.id, "自动存档的 rollback_of 应指向被回滚的那一版"
    assert safety.name.startswith("回滚前自动存档"), (
        f"自动存档的名字应以「回滚前自动存档」开头，实际是 {safety.name}"
    )


def test_rollback_leaves_api_key_untouched(db, seeded):
    """回滚不碰密钥：快照里没有密钥，回滚后密钥原样还在。"""
    set_setting(db, "llm_api_key_encrypted", "keep-me")
    set_setting(db, "llm_model", "snapshot-model")
    db.commit()

    snapshot = capture(db, name="发布 D", user=seeded.supervisor)
    db.commit()

    set_setting(db, "llm_model", "changed-model")
    db.commit()

    restore(db, snapshot, seeded.supervisor)
    assert get_setting(db, "llm_api_key_encrypted") == "keep-me", "回滚不应改动 API Key"
    assert get_setting(db, "llm_model") == "snapshot-model", "回滚应还原 llm_model"


def test_rollback_clears_node_override_row(db, seeded):
    """快照时节点没有覆盖，之后加的覆盖会被回滚清掉（表里的这行被删掉）。"""
    snapshot = capture(db, name="发布 E", user=seeded.supervisor)
    db.commit()
    assert db.get(LLMNodeConfig, "safety") is None, "存快照时 safety 节点不应有覆盖行"

    db.add(LLMNodeConfig(node_id="safety", temperature=0.5))
    db.commit()
    assert db.get(LLMNodeConfig, "safety") is not None, "覆盖行没写进去"

    rollback = restore(db, snapshot, seeded.supervisor)
    assert "safety" in rollback["changed_nodes"], "被清掉的节点应出现在改动项里"
    assert db.get(LLMNodeConfig, "safety") is None, "回滚后 safety 节点的覆盖行应被删掉"


def test_version_number_keeps_growing(db, seeded):
    """版本号按已有最大版本号递增。"""
    first = capture(db, name="第一版", user=seeded.supervisor)
    second = capture(db, name="第二版", user=seeded.supervisor)
    third = capture(db, name="第三版", user=seeded.supervisor)
    db.commit()

    assert (first.version, second.version, third.version) == (
        "v1",
        "v2",
        "v3",
    ), "版本号应依次递增"


def test_legacy_node_rows_stay_out_of_snapshot(db, seeded):
    """旧主链遗留的节点行不进快照：运行时根本不读它，回滚也认不了。"""
    db.add(LLMNodeConfig(node_id="planner", temperature=0.3))
    db.commit()

    snapshot = capture(db, name="带旧节点的快照", user=seeded.supervisor)
    db.commit()

    assert "planner" not in snapshot.content["llm_nodes"], "旧节点行不该进快照"
    assert snapshot.content["llm_nodes"].get("safety") is None, "没设的节点不应凭空出现"
