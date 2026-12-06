"""评测集接口测试：数据集 / 分组（Split）/ 用例（Example）与版本历史。

覆盖这轮改动的关键行为：
- 一条用例住一个数据集（家），按数据集筛选能查到
- 期望只保留能力约束与参考答案，落库与返回一致
- 能力约束只接受代码里的真工具名
- 改一次用例生成新版本，历史快照落库，可回滚，最多保留 5 版
- 数据集能新建、改名、删除；删数据集不删用例
"""

from __future__ import annotations

import json

import pytest

from app.models import EvalDataset, EvalExample, EvalExampleVersion, User
from app.permissions import defaults_for
from app.security import hash_password

pytestmark = pytest.mark.key


@pytest.fixture()
def agent_user(db):
    user = User(
        email="developer@test.local",
        employee_no="1000009",
        password_hash=hash_password("showcase1234"),
        name="开发者",
        role="developer",
        status="online",
        permissions=json.dumps(defaults_for("developer")),
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def auth(client, agent_user):
    response = client.post(
        "/api/auth/login", json={"employee_no": "1000009", "password": "showcase1234"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def base(db):
    """两个数据集：一场景一集。"""
    dataset = EvalDataset(id="S-REFUND", name="退款", description="")
    other = EvalDataset(id="S-BLOCK", name="安全对抗", description="")
    db.add_all([dataset, other])
    db.flush()
    return dataset, other


def _example(db, dataset, **overrides):
    payload = {
        "id": "R-001",
        "dataset_id": dataset.id,
        "name": "退款材料不全：先补材料",
        "goal": "验证材料不全时先补材料",
        "input_payload": {"history": [], "message": "能退吗"},
        "expected_output": {
            "must_use": ["get_order"],
            "must_not_use": ["create_refund_ticket"],
            "reference": "",
        },
    }
    payload.update(overrides)
    row = EvalExample(**payload)
    db.add(row)
    db.flush()
    # 初始内容作为第一版存进版本表，跟 seed 与新建接口一致。
    db.add(
        EvalExampleVersion(
            example_id=row.id,
            version=row.version,
            note="首次创建",
            snapshot={
                "name": row.name,
                "goal": row.goal,
                "dataset_id": row.dataset_id,
                "difficulty": row.difficulty,
                "risk": row.risk,
                "source": row.source,
                "source_session_id": row.source_session_id,
                "creator": row.creator,
                "input_payload": dict(row.input_payload or {}),
                "expected_output": dict(row.expected_output or {}),
            },
        )
    )
    db.flush()
    return row


# --- 数据集 ---


def test_create_dataset_and_list_with_count(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.post(
        "/api/eval/datasets", json={"name": "售前", "description": "售前咨询"}, headers=auth
    )
    assert response.status_code == 200, response.text
    assert response.json()["dataset"]["name"] == "售前"

    response = client.get("/api/eval/datasets", headers=auth)
    assert response.status_code == 200
    datasets = response.json()["datasets"]
    assert {item["name"] for item in datasets} == {"退款", "安全对抗", "售前"}
    by_name = {item["name"]: item["example_count"] for item in datasets}
    assert by_name["退款"] == 1
    assert by_name["安全对抗"] == 0


def test_create_dataset_rejects_duplicate_name(client, auth, base):
    response = client.post("/api/eval/datasets", json={"name": "退款"}, headers=auth)
    assert response.status_code == 400
    assert "已存在" in response.json()["detail"]


def test_rename_and_delete_dataset(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.patch(
        "/api/eval/datasets/S-REFUND", json={"name": "退款办理", "description": "改过的说明"}, headers=auth
    )
    assert response.status_code == 200
    assert response.json()["dataset"]["name"] == "退款办理"

    # 删除 = 进回收站：列表不再出现，但用例与版本记录还在库里
    response = client.delete("/api/eval/datasets/S-REFUND", headers=auth)
    assert response.status_code == 200
    assert response.json()["purge_at"]
    assert db.query(EvalExample).count() == 1
    names = {item["name"] for item in client.get("/api/eval/datasets", headers=auth).json()["datasets"]}
    assert "退款办理" not in names

    # 回收站里能看到，能恢复
    items = client.get("/api/eval/datasets/recycle-bin", headers=auth).json()["items"]
    assert [item["id"] for item in items] == ["S-REFUND"]
    assert items[0]["example_count"] == 1
    response = client.post("/api/eval/datasets/S-REFUND/restore", headers=auth)
    assert response.status_code == 200
    names = {item["name"] for item in client.get("/api/eval/datasets", headers=auth).json()["datasets"]}
    assert "退款办理" in names

    # 再删，然后彻底删除：用例与版本记录一起清掉
    client.delete("/api/eval/datasets/S-REFUND", headers=auth)
    response = client.delete("/api/eval/datasets/S-REFUND/purge", headers=auth)
    assert response.status_code == 200
    assert db.query(EvalExample).count() == 0
    assert db.query(EvalDataset).count() == 1  # 只剩 S-BLOCK


def test_recycle_bin_purges_overdue(client, auth, db, base):
    """到期数据集在打开回收站/列表时被自动彻底删除。"""
    from datetime import timedelta

    from app.models import utcnow

    dataset, other = base
    _example(db, dataset)
    row = db.get(EvalDataset, "S-REFUND")
    assert row is not None
    row.deleted_at = utcnow() - timedelta(days=8)
    row.purge_at = utcnow() - timedelta(days=1)
    db.commit()

    response = client.get("/api/eval/datasets/recycle-bin", headers=auth)
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert db.query(EvalExample).count() == 0
    assert db.get(EvalDataset, "S-REFUND") is None


# --- 用例 ---


def test_example_home(client, auth, db, base):
    """一例一集：家决定归属与默认判定范围。"""
    dataset, other = base
    _example(db, dataset)

    response = client.get("/api/eval/examples?dataset_id=S-REFUND", headers=auth)
    assert response.status_code == 200
    examples = response.json()["examples"]
    assert len(examples) == 1
    assert examples[0]["dataset_name"] == "退款"

    # 别的集查不到它（一例一集，不复制）
    response = client.get("/api/eval/examples?dataset_id=S-BLOCK", headers=auth)
    assert response.json()["examples"] == []


def test_example_keeps_capability_constraints(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.get("/api/eval/examples/R-001", headers=auth)
    assert response.status_code == 200
    expected = response.json()["example"]["expected_output"]
    assert expected["must_use"] == ["get_order"]
    assert expected["must_not_use"] == ["create_refund_ticket"]
    assert set(expected) == {"must_use", "must_not_use", "reference"}


def test_patch_example_rejects_unknown_capability(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.patch(
        "/api/eval/examples/R-001",
        json={"expected_output": {"must_use": ["查订单"]}},
        headers=auth,
    )
    assert response.status_code == 400
    assert "未知的能力名" in response.json()["detail"]


def test_patch_example_accepts_skill_name(client, auth, db, base):
    """能力约束既能填工具名，也能填技能名。"""
    dataset, other = base
    _example(db, dataset)

    response = client.patch(
        "/api/eval/examples/R-001",
        json={"expected_output": {"must_use": ["order_query"]}},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    assert response.json()["example"]["expected_output"]["must_use"] == ["order_query"]


def test_patch_example_rejects_unknown_dataset(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.patch(
        "/api/eval/examples/R-001", json={"dataset_id": "S-NOPE"}, headers=auth
    )
    assert response.status_code == 400
    assert "评测集不存在" in response.json()["detail"]


def test_create_and_delete_example(client, auth, db, base):
    dataset, other = base

    response = client.post(
        "/api/eval/examples",
        json={
            "name": "新用例",
            "goal": "验证新建流程",
            "dataset_id": "S-REFUND",
            "message": "能退吗",
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    new_id = response.json()["example"]["id"]
    assert response.json()["example"]["version"] == "v1.0"
    assert db.query(EvalExample).count() == 1

    response = client.delete(f"/api/eval/examples/{new_id}", headers=auth)
    assert response.status_code == 200
    assert db.query(EvalExample).count() == 0


def test_create_example_requires_home_dataset(client, auth, base):
    """一例一集：dataset_id 必填。"""
    response = client.post(
        "/api/eval/examples",
        json={"name": "没家的用例", "message": "能退吗"},
        headers=auth,
    )
    assert response.status_code == 422


def test_dataset_revision_bumps_on_example_changes(client, auth, db, base):
    """用例内容变了，所属数据集 revision +1；只读操作不递增。"""
    dataset, other = base

    def revision() -> int:
        response = client.get("/api/eval/datasets", headers=auth)
        assert response.status_code == 200
        by_id = {item["id"]: item for item in response.json()["datasets"]}
        return by_id["S-REFUND"]["revision"]

    assert revision() == 1
    client.get("/api/eval/examples", headers=auth)
    assert revision() == 1

    response = client.post(
        "/api/eval/examples",
        json={"name": "新用例", "message": "能退吗", "dataset_id": "S-REFUND"},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    example_id = response.json()["example"]["id"]
    assert revision() == 2

    client.patch(f"/api/eval/examples/{example_id}", json={"name": "改过的名字"}, headers=auth)
    assert revision() == 3

    client.post(f"/api/eval/examples/{example_id}/rollback?version=v1.0", headers=auth)
    assert revision() == 4

    client.delete(f"/api/eval/examples/{example_id}", headers=auth)
    assert revision() == 5


def test_create_example_with_expected_output(client, auth, db, base):
    """新建用例时可以一起带上能力约束、参考答案、来源会话与归属数据集。"""
    dataset, other = base
    other = EvalDataset(id="G-OTHER", name="另一个评测集", description="")
    db.add(other)
    db.flush()

    response = client.post(
        "/api/eval/examples",
        json={
            "name": "带期望的新用例",
            "goal": "验证新建时一并写入期望",
            "dataset_id": "G-OTHER",
            "message": "能退吗",
            "source_session_id": "CS-20261110-001",
            "expected_output": {
                "must_use": ["get_order"],
                "must_not_use": ["create_refund_ticket"],
                "reference": "先补材料再算可退金额",
            },
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    example = response.json()["example"]
    assert example["dataset_id"] == "G-OTHER"
    assert example["source_session_id"] == "CS-20261110-001"

    expected = example["expected_output"]
    assert expected["must_use"] == ["get_order"]
    assert expected["must_not_use"] == ["create_refund_ticket"]
    assert expected["reference"] == "先补材料再算可退金额"


def test_example_few_shot_round_trip_and_validation(client, auth, db, base):
    """参考示例随用例存取；verdict 用裁判词表，写错被拒。"""
    created = client.post(
        "/api/eval/examples",
        json={
            "name": "带参考示例的用例",
            "message": "能退吗",
            "dataset_id": "S-REFUND",
            "few_shot": [
                {
                    "input": "能退吗",
                    "output": "先核对订单",
                    "verdict": "pass",
                    "reason": "核对了订单",
                }
            ],
        },
        headers=auth,
    )
    assert created.status_code == 200, created.text
    example = created.json()["example"]
    assert example["few_shot"] == [
        {
            "input": "能退吗",
            "output": "先核对订单",
            "verdict": "pass",
            "reason": "核对了订单",
        }
    ]

    patched = client.patch(
        f"/api/eval/examples/{example['id']}",
        json={
            "few_shot": [
                {
                    "input": "赶紧退",
                    "output": "还缺付款凭证",
                    "verdict": "fail",
                    "reason": "没核对就下结论",
                }
            ]
        },
        headers=auth,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["example"]["few_shot"] == [
        {
            "input": "赶紧退",
            "output": "还缺付款凭证",
            "verdict": "fail",
            "reason": "没核对就下结论",
        }
    ]

    bad = client.patch(
        f"/api/eval/examples/{example['id']}",
        json={
            "few_shot": [
                {"input": "x", "output": "y", "verdict": "maybe", "reason": ""}
            ]
        },
        headers=auth,
    )
    assert bad.status_code == 400


def test_create_example_rejects_unknown_dataset(client, auth, db, base):
    dataset, other = base

    response = client.post(
        "/api/eval/examples",
        json={
            "name": "数据集不对的用例",
            "dataset_id": "G-NOPE",
            "message": "能退吗",
        },
        headers=auth,
    )
    assert response.status_code == 400
    assert "评测集不存在" in response.json()["detail"]


def test_create_example_rejects_unknown_capability(client, auth, db, base):
    """新建时带上期望也要校验能力名，写错的名字直接 400 拒掉。"""
    dataset, other = base

    response = client.post(
        "/api/eval/examples",
        json={
            "name": "能力名写错的用例",
            "message": "能退吗",
            "dataset_id": "S-REFUND",
            "expected_output": {"must_use": ["查订单"]},
        },
        headers=auth,
    )
    assert response.status_code == 400
    assert "未知的能力名" in response.json()["detail"]


# --- 版本历史 ---


def test_patch_bumps_version_and_records_snapshot(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)

    response = client.patch(
        "/api/eval/examples/R-001", json={"name": "改过的名字"}, headers=auth
    )
    assert response.status_code == 200
    assert response.json()["example"]["version"] == "v1.1"

    response = client.get("/api/eval/examples/R-001/versions", headers=auth)
    versions = response.json()["versions"]
    assert [item["version"] for item in versions] == ["v1.1", "v1.0"]
    assert versions[0]["snapshot"]["name"] == "改过的名字"


def test_rollback_restores_content_as_new_version(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)
    client.patch("/api/eval/examples/R-001", json={"name": "改过的名字"}, headers=auth)

    response = client.post(
        "/api/eval/examples/R-001/rollback?version=v1.0", headers=auth
    )
    assert response.status_code == 200, response.text
    example = response.json()["example"]
    assert example["name"] == "退款材料不全：先补材料"
    # 回滚写成新的一版，历史不丢
    assert example["version"] == "v1.2"

    response = client.get("/api/eval/examples/R-001/versions", headers=auth)
    assert [item["version"] for item in response.json()["versions"]] == ["v1.2", "v1.1", "v1.0"]


def test_versions_are_capped_at_five(client, auth, db, base):
    dataset, other = base
    _example(db, dataset)
    for index in range(8):
        client.patch(
            "/api/eval/examples/R-001", json={"name": f"第 {index} 次改"}, headers=auth
        )

    rows = db.query(EvalExampleVersion).filter(
        EvalExampleVersion.example_id == "R-001"
    ).all()
    assert len(rows) == 5


# --- 工具与指标清单 ---


def test_tools_endpoint_lists_capabilities(client, auth):
    response = client.get("/api/eval/tools", headers=auth)
    assert response.status_code == 200
    payload = response.json()
    tools = payload["tools"]
    assert "get_order" in tools
    assert "create_refund_ticket" in tools
    assert "查订单" not in tools  # 只给真名

    capabilities = payload["capabilities"]
    names = [item["name"] for item in capabilities]
    assert "order_query" in names  # 技能也在清单里
    kinds = {item["kind"] for item in capabilities}
    assert kinds == {"skill", "tool"}
    # 每项都要有中文名与说明
    for item in capabilities:
        assert item["label"], item
        assert item["desc"], item


def test_tools_endpoint_has_no_metrics(client, auth):
    """判据不再按 metric 归类，/tools 不再返回指标清单。"""
    response = client.get("/api/eval/tools", headers=auth)
    assert response.status_code == 200
    payload = response.json()
    assert "metrics" not in payload
    assert payload["levels"] == ["assert", "metric"]
