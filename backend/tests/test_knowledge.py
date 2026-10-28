from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.agent.knowledge import (
    MarkdownKnowledgeSource,
    ObsidianKnowledgeSource,
    get_knowledge_source,
)
from app.agent.tools import get_rule
from app.config import settings
from app.models import Product
from app.seed import create_eval_engine
from app.services.rules import quote_refund


def test_markdown_search_returns_path_title_and_text(tmp_path):
    (tmp_path / "platform.md").write_text(
        "# 平台介绍\n\n## 营业时间\n\n每日 09:00–21:00 在线。\n\n## 优惠券\n\n以订单页为准。\n",
        encoding="utf-8",
    )
    source = MarkdownKnowledgeSource(tmp_path)

    hits = source.search("营业时间")

    assert hits
    assert hits[0].title == "营业时间"
    assert hits[0].path == "platform.md"
    assert "09:00" in hits[0].text


def test_markdown_search_empty_when_no_match(tmp_path):
    (tmp_path / "platform.md").write_text("# 平台介绍\n\n营业时间 09:00。", encoding="utf-8")
    source = MarkdownKnowledgeSource(tmp_path)

    assert source.search("不存在的词") == []


def test_markdown_get_by_doc_id(tmp_path):
    (tmp_path / "faq.md").write_text("# 常见问题\n\n## 退款\n\n按规则处理。", encoding="utf-8")
    source = MarkdownKnowledgeSource(tmp_path)
    hit = source.search("退款")[0]

    found = source.get(hit.doc_id)
    assert found is not None
    assert found.doc_id == hit.doc_id
    assert found.text == hit.text


def test_obsidian_adapter_uses_same_interface(tmp_path):
    (tmp_path / "cooperation.md").write_text(
        "# 合作联系方式\n\npartner@ttzm.example.com", encoding="utf-8"
    )
    source = ObsidianKnowledgeSource(tmp_path)

    hits = source.search("合作")

    assert hits
    assert hits[0].path == "cooperation.md"
    assert "partner@" in hits[0].text


def test_seed_products_have_scenic_id_and_customer_page():
    engine = create_eval_engine()
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    db = Session()
    try:
        products = db.query(Product).all()
        assert products
        assert all(product.scenic_area_id for product in products)
        assert all(product.customer_page_url for product in products)
    finally:
        db.close()


def test_source_factory_switches_implementations(monkeypatch):
    monkeypatch.setattr(settings, "knowledge_source", "markdown")
    assert isinstance(get_knowledge_source(), MarkdownKnowledgeSource)

    monkeypatch.setattr(settings, "knowledge_source", "obsidian")
    assert isinstance(get_knowledge_source(), ObsidianKnowledgeSource)


def test_policy_reads_from_refund_rules_not_markdown(seeded, db, tmp_path):
    (tmp_path / "faq.md").write_text(
        "# 退款政策\n\n这里写了一个错误的示例：任何订单都可退 999 元。",
        encoding="utf-8",
    )
    source = MarkdownKnowledgeSource(tmp_path)
    assert source.search("退款政策")

    rule = get_rule(db, seeded.zoo.id)
    assert rule is not None
    assert rule.policy_text == seeded.zoo_rule.policy_text
    quote = quote_refund(seeded.order_full, rule)
    assert quote.policy_text == seeded.zoo_rule.policy_text
    assert "999" not in quote.policy_text
