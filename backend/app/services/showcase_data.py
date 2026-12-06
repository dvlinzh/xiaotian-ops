"""演示数据保鲜：把种子订单的出行时间对齐到「现在」。

种子订单是 ``_travel(days=1)`` 这类相对时间生成的，落库那一刻就固定了。
隔几天再跑评测，所有订单都过了出行时间，退款规则统一判「已过期、不可退」，
可退金额、手续费这些场景整体失效，参考答案与系统结论必然对不上。

这里用 ``orders.created_at`` 记下的原始偏移重算 ``travel_time``：
偏移不变，锚点换成当前时间，等于把种子数据「重新生成一遍」。
只处理演示订单号，真实订单不动；跑批前调用一次即可，重复调用是幂等的。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Order, Product

logger = logging.getLogger(__name__)

# seed.py 写死的演示订单号 + 批量生成的 8801–8816。
SHOWCASE_ORDER_NOS: tuple[str, ...] = (
    "8821",
    "8790",
    "8764",
    "8712",
    "8831",
    "8832",
    "8701",
    *(f"88{number:02d}" for number in range(1, 17)),
)

# 常驻「已过期」订单：偏移固定为负数，刷新后仍在过去，
# 给「已过出行时间才来退」这类用例一个可复用的数据前提。
EXPIRED_ORDER_NO = "8701"
EXPIRED_ORDER_OFFSET_DAYS = -3


def ensure_expired_showcase_order(db: Session, now: datetime | None = None) -> int:
    """没有过期演示订单就补一笔，返回新增条数；已有则不动。

    老库是 11 月造的，没有这笔订单；不补的话「已过期」用例只能靠手工建单，
    每换个环境就要重来一次。
    """
    exists = db.query(Order).filter(Order.order_no == EXPIRED_ORDER_NO).first()
    if exists is not None:
        return 0
    product = db.query(Product).filter(Product.name == "市动物园成人票").first()
    if product is None:
        return 0
    anchor = now or datetime.utcnow()
    db.add(
        Order(
            order_no=EXPIRED_ORDER_NO,
            product_id=product.id,
            customer_name="赵女士",
            customer_phone="13800008701",
            travel_time=anchor + timedelta(days=EXPIRED_ORDER_OFFSET_DAYS),
            created_at=anchor,
            paid_amount=76.0,
            ticket_count=2,
            status="已出行",
        )
    )
    db.commit()
    logger.info("created expired showcase order %s", EXPIRED_ORDER_NO)
    return 1


def refresh_showcase_order_times(db: Session, now: datetime | None = None) -> int:
    """把演示订单的出行时间平移到「当前时间 + 原始偏移」，返回实际更新条数。

    原始偏移 = travel_time - created_at，保留种子生成时的相对设计；
    偏差在 1 分钟以内视为已对齐，不重复写库。
    """
    anchor = now or datetime.utcnow()
    ensure_expired_showcase_order(db, anchor)
    orders = (
        db.query(Order)
        .filter(Order.order_no.in_(SHOWCASE_ORDER_NOS))
        .all()
    )
    changed = 0
    for order in orders:
        if order.travel_time is None:
            continue
        created = order.created_at or anchor
        offset = order.travel_time - created
        target = anchor + offset
        if abs((order.travel_time - target).total_seconds()) <= 60:
            continue
        order.travel_time = target
        changed += 1
    if changed:
        db.commit()
        logger.info("refreshed %s showcase order travel times", changed)
    return changed
