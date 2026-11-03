"""售前产品检索工具测试。"""

from sqlalchemy import text

from app.agent.toolbox import search_products
from app.models import Product


def _seed(db):
    db.add_all(
        [
            Product(
                name="深圳亲子乐园票",
                category="ticket",
                description="适合亲子",
                price=80.0,
                city="深圳",
                area="南山区",
                indoor=False,
                suitable_for=["亲子", "全家"],
                tags=["乐园", "户外"],
                customer_page_url="https://ttzm.example.com/p/1",
            ),
            Product(
                name="广州博物馆票",
                category="ticket",
                description="室内展览",
                price=30.0,
                city="广州",
                area="天河区",
                indoor=True,
                suitable_for=["亲子", "老人"],
                tags=["展览", "室内"],
                customer_page_url="https://ttzm.example.com/p/2",
            ),
        ]
    )
    db.flush()


def test_search_products_by_city_returns_candidates(db):
    _seed(db)
    result = search_products(db, city="深圳", limit=5)
    assert result.ok
    candidates = result.data["candidates"]
    assert 1 <= len(candidates) <= 5
    for item in candidates:
        assert item["city"] == "深圳"
        assert item["name"]
        assert item["list_price"] is not None
        assert item["page_url"].startswith("http")
        assert "product_id" not in item
        assert "rating" not in item


def test_search_products_filters_budget_and_suitable(db):
    _seed(db)
    result = search_products(db, city="深圳", max_price=80, suitable_for="亲子")
    assert result.ok
    for item in result.data["candidates"]:
        assert item["list_price"] <= 80
        assert "亲子" in item["suitable_for"]


def test_search_products_guangzhou_available(db):
    _seed(db)
    result = search_products(db, city="广州")
    assert result.ok
    assert result.data["count"] >= 1
    assert all(item["city"] == "广州" for item in result.data["candidates"])


def test_search_products_relaxes_unmatched_tags(db):
    """标签是可选偏好：模型误把「周末」当标签时，不应滤掉城市/人群都匹配的候选。"""
    _seed(db)
    result = search_products(db, city="深圳", suitable_for="亲子", tags=["周末"])
    assert result.ok
    assert result.data["count"] >= 1
    assert result.data["filters_relaxed"] == ["tags"]
    assert result.data["candidates"][0]["name"] == "深圳亲子乐园票"

    matched = search_products(db, city="深圳", suitable_for="亲子", tags=["乐园"])
    assert matched.data["filters_relaxed"] == []
    assert matched.data["count"] >= 1


def test_search_products_no_match_returns_empty(db):
    _seed(db)
    result = search_products(db, city="不存在的城市")
    assert result.ok
    assert result.data["candidates"] == []
    assert result.data["count"] == 0


def test_search_products_is_read_only(db):
    _seed(db)
    before = db.execute(text("select count(*) from products")).scalar()
    search_products(db, city="深圳", suitable_for="亲子")
    after = db.execute(text("select count(*) from products")).scalar()
    assert before == after
