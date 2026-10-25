"""P2-lite 产品检索：只用现有 Product.name/category/description 做关键词匹配。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Product

COMPANION_KEYWORDS = {
    "情侣": ("温泉", "古镇", "美术馆", "双人", "夜游", "博物馆"),
    "亲子": ("亲子", "动物园", "海洋馆", "儿童", "乐园", "研学", "采摘"),
    "朋友": ("夜游", "古镇", "水上乐园", "缆车", "露营", "演出"),
    "家人": ("古镇", "民宿", "植物园", "森林公园", "温泉", "农家乐"),
    "同事": ("夜游", "古镇", "水上乐园", "演出"),
}

CATEGORY_LABELS = {"ticket": "门票", "travel": "周边游"}


def search_products(
    db: Session,
    *,
    companions=None,
    preferences=None,
    limit: int = 3,
) -> list[Product]:
    keywords: list[str] = []
    for label in companions or []:
        keywords.extend(COMPANION_KEYWORDS.get(label, ()))
    keywords.extend(preferences or [])
    keywords = list(dict.fromkeys(keywords))
    if not keywords:
        return []
    scored: list[tuple[int, Product]] = []
    for product in db.query(Product).order_by(Product.id.asc()).all():
        haystack = " ".join(
            filter(None, [product.name, product.category or "", product.description or ""])
        )
        score = sum(1 for keyword in keywords if keyword in haystack)
        if score:
            scored.append((score, product))
    scored.sort(key=lambda item: (-item[0], item[1].id))
    return [product for _, product in scored[:limit]]


def serialize(product: Product) -> dict:
    return {
        "id": product.id,
        "name": product.name,
        "category": product.category or "",
        "category_label": CATEGORY_LABELS.get(product.category or "", "产品"),
        "reason": product.description or "",
        "availability": "天天周末在售",
    }
