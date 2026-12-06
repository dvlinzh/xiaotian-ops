from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import (
    Order,
    Product,
    ProductAvailability,
    RefundRule,
    RescheduleRule,
    User,
)
from app.security import hash_password
from app.permissions import defaults_for

# bcrypt 很贵：同一份测试密码只算一次，所有用例复用。
TEST_PASSWORD_HASH = hash_password("showcase1234")


@pytest.fixture()
def deterministic_replies(monkeypatch):
    """状态机测试显式走确定性回退路径；模型优先由 reply_policy 专项测试覆盖。"""
    from app.config import settings

    monkeypatch.setattr(settings, "reply_policy_v2", False)


@pytest.fixture(scope="session")
def db_template(tmp_path_factory):
    """建一次空表结构，每个用例复制一份，避免反复 create_all。"""
    path = tmp_path_factory.mktemp("db-template") / "test.db"
    engine = create_engine(
        f"sqlite:///{path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    engine.dispose()
    return path


@pytest.fixture()
def db(tmp_path, db_template):
    db_path = tmp_path / "test.db"
    shutil.copyfile(db_template, db_path)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def agent_headers(client, seeded):
    response = client.post(
        "/api/auth/login",
        json={"employee_no": "1000000", "password": "showcase1234"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def seeded(db):
    agent = User(
        email="agent@test.local",
        employee_no="1000000",
        password_hash=TEST_PASSWORD_HASH,
        name="小周",
        role="agent",
        status="online",
        permissions=json.dumps(defaults_for("agent"), ensure_ascii=False),
    )
    supervisor = User(
        email="supervisor@test.local",
        employee_no="1000001",
        password_hash=TEST_PASSWORD_HASH,
        name="林主管",
        role="supervisor",
        status="online",
        permissions=json.dumps(defaults_for("supervisor"), ensure_ascii=False),
    )
    db.add_all([agent, supervisor])
    db.flush()

    zoo = Product(
        name="市动物园成人票",
        price=80.0,
        scenic_area_id="SA-TEST-1",
        customer_page_url="https://ttzm.example.com/products/test-1",
    )
    museum = Product(
        name="博物馆特展票",
        price=60.0,
        scenic_area_id="SA-TEST-2",
        customer_page_url="https://ttzm.example.com/products/test-2",
    )
    hot_spring = Product(
        name="温泉一日游",
        price=300.0,
        scenic_area_id="SA-TEST-3",
        customer_page_url="https://ttzm.example.com/products/test-3",
    )
    db.add_all([zoo, museum, hot_spring])
    db.flush()

    zoo_rule = RefundRule(
        product_id=zoo.id,
        version="v2026-09",
        policy_text="出行前 24 小时可退，手续费 0。",
        refund_window_hours=24,
        fee_rate=0.0,
    )
    museum_rule = RefundRule(
        product_id=museum.id,
        version="v2026-09",
        policy_text="出行前 2 小时可退，收取 70% 手续费。",
        refund_window_hours=2,
        fee_rate=0.7,
    )
    hot_rule = RefundRule(
        product_id=hot_spring.id,
        version="v2026-09",
        policy_text="出行前 48 小时内不可退；病假、天气等例外需提供证明材料。",
        refund_window_hours=48,
        fee_rate=1.0,
        evidence_required=True,
        evidence_types=["就诊记录", "就医付款凭证"],
    )
    db.add_all([zoo_rule, museum_rule, hot_rule])
    db.flush()

    today = datetime.now().date()
    for product in (zoo, museum, hot_spring):
        db.add(
            RescheduleRule(
                product_id=product.id,
                version="v2026-09",
                policy_text="出行前 24 小时可改期一次，收取 10% 手续费。",
                window_hours=24,
                fee_rate=0.1,
            )
        )
        for offset in range(1, 8):
            db.add(
                ProductAvailability(
                    product_id=product.id,
                    slot_date=(today + timedelta(days=offset)).isoformat(),
                    remaining=10,
                )
            )
    db.flush()

    now = datetime.utcnow()
    order_full = Order(
        order_no="8821",
        product_id=zoo.id,
        customer_name="张女士",
        customer_phone="13800008821",
        travel_time=now + timedelta(days=3),
        paid_amount=128.0,
    )
    order_fee = Order(
        order_no="8790",
        product_id=museum.id,
        customer_name="李先生",
        customer_phone="13900008790",
        travel_time=now + timedelta(hours=3),
        paid_amount=88.0,
    )
    order_no_refund = Order(
        order_no="8764",
        product_id=hot_spring.id,
        customer_name="王女士",
        customer_phone="13700008764",
        travel_time=now + timedelta(hours=49),
        paid_amount=256.0,
    )
    order_past = Order(
        order_no="8700",
        product_id=zoo.id,
        customer_name="赵先生",
        customer_phone="13600008700",
        travel_time=now - timedelta(hours=1),
        paid_amount=50.0,
    )
    db.add_all([order_full, order_fee, order_no_refund, order_past])
    db.commit()

    return SimpleNamespace(
        agent=agent,
        supervisor=supervisor,
        zoo=zoo,
        museum=museum,
        hot_spring=hot_spring,
        zoo_rule=zoo_rule,
        museum_rule=museum_rule,
        hot_rule=hot_rule,
        order_full=order_full,
        order_fee=order_fee,
        order_no_refund=order_no_refund,
        order_past=order_past,
    )
