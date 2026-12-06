from __future__ import annotations

import json

from app.models import User
from app.permissions import defaults_for

try:
    from tests.conftest import TEST_PASSWORD_HASH
    TEST_PASSWORD = "showcase1234"
except ImportError:
    # 原始开发项目的夹具还叫 demo1234；同一份用例两边都能跑。
    from app.security import hash_password

    TEST_PASSWORD_HASH = hash_password("demo1234")
    TEST_PASSWORD = "demo1234"


def _developer(db) -> User:
    user = User(
        email="developer@test.local",
        employee_no="1000002",
        password_hash=TEST_PASSWORD_HASH,
        name="开发者",
        role="developer",
        status="online",
        permissions=json.dumps(defaults_for("developer"), ensure_ascii=False),
    )
    db.add(user)
    db.commit()
    return user


def _login(client, employee_no: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"employee_no": employee_no, "password": TEST_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_copilot_overview_defaults_to_enabled(client, db, seeded):
    _developer(db)
    headers = _login(client, "1000002")

    response = client.get("/api/copilot/overview", headers=headers)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["config"] == {
        "enabled": True,
        "suggestion_limit": 2,
        "show_evidence_link": True,
    }
    assert payload["personal_enabled"] is True
    assert payload["effective_enabled"] is True
    assert payload["can_manage"] is True
    assert payload["online"]["think"].startswith("think-")
    assert payload["online"]["respond"].startswith("respond-")


def test_developer_can_update_config_and_personal_preference(client, db, seeded):
    _developer(db)
    headers = _login(client, "1000002")

    response = client.put(
        "/api/copilot/config",
        headers=headers,
        json={"enabled": True, "suggestion_limit": 3, "show_evidence_link": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["config"]["suggestion_limit"] == 3
    assert response.json()["config"]["show_evidence_link"] is False

    response = client.put(
        "/api/copilot/preference",
        headers=headers,
        json={"enabled": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["personal_enabled"] is False
    assert response.json()["effective_enabled"] is False


def test_agent_cannot_update_global_config_but_can_toggle_self(client, seeded):
    headers = _login(client, "1000000")

    response = client.put(
        "/api/copilot/config",
        headers=headers,
        json={"enabled": False, "suggestion_limit": 1, "show_evidence_link": False},
    )
    assert response.status_code == 403

    response = client.put(
        "/api/copilot/preference",
        headers=headers,
        json={"enabled": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["personal_enabled"] is False
    assert response.json()["effective_enabled"] is False
