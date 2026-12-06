"""后台订单页接口：列表、详情、退款、改资料、两类备注。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Order, User
from ..schemas import (
    AdminOrderOut,
    OrderBatchRefundIn,
    OrderBatchRefundOut,
    OrderCustomerIn,
    OrderNoteIn,
    OrderNoteOut,
    OrderRefundIn,
)
from ..security import permissions_of, require_roles
from ..services import order_notes as note_service
from ..services import orders as order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])

READ_ROLES = ("agent", "supervisor", "developer")
WRITE_ROLES = ("agent", "supervisor")


def _get_order(db: Session, order_no: str) -> Order:
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    return order


def _payload(
    db: Session, order: Order, *, with_notes: bool = True, private: bool = False
) -> dict:
    refunds = order_service._refund_payloads(db, [order.id]).get(order.id, [])
    payload = order_service.order_payload(db, order, refunds=refunds)
    quantity = max(1, int(order.ticket_count or 1))
    payload.update(
        {
            "supplier": "",
            "channel": "",
            "unit_price": round(float(order.paid_amount or 0) / quantity, 2),
            "notes": note_service.list_notes(db, order) if with_notes else [],
        }
    )
    if private:
        # 编辑出行人资料时回填原始值；列表接口不返回完整手机号/证件号。
        payload["customer_phone"] = order.customer_phone or ""
        payload["customer_id_no"] = order.customer_id_no or ""
    return payload


def _can_see_private(user: User) -> bool:
    return permissions_of(user).get("orders") == "edit"


@router.get("", response_model=list[AdminOrderOut])
def list_orders(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> list[dict]:
    orders = db.query(Order).order_by(Order.created_at.desc(), Order.id.desc()).all()
    refunds = order_service._refund_payloads(db, [order.id for order in orders])
    return [
        {
            **order_service.order_payload(
                db, order, refunds=refunds.get(order.id, [])
            ),
            "supplier": "",
            "channel": "",
            "unit_price": round(
                float(order.paid_amount or 0) / max(1, int(order.ticket_count or 1)), 2
            ),
            "notes": [],
        }
        for order in orders
    ]


@router.post("/batch-refund", response_model=OrderBatchRefundOut)
def batch_refund(
    payload: OrderBatchRefundIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WRITE_ROLES)),
) -> dict:
    order_nos = list(dict.fromkeys(no.strip() for no in payload.order_nos if no.strip()))
    if len(order_nos) < 2:
        raise HTTPException(status_code=400, detail="批量退款至少选择 2 笔订单")
    orders = db.query(Order).filter(Order.order_no.in_(order_nos)).all()
    by_no = {order.order_no: order for order in orders}
    missing = [no for no in order_nos if no not in by_no]
    if missing:
        raise HTTPException(status_code=404, detail=f"订单不存在：{'、'.join(missing)}")

    # 不限制同一产品：每笔订单各自算价、各自判断能否退，一次提交可以跨产品
    plans: list[dict] = []
    total_refund = 0.0
    total_supplier = 0.0
    for order in orders:
        quote = order_service.refund_quote_for(db, order)
        remaining = int(quote["remaining_quantity"])
        if remaining <= 0:
            raise HTTPException(status_code=400, detail=f"订单 {order.order_no} 已无剩余份数")
        if quote["eligible"]:
            amount = round(float(quote["suggested_amount"]), 2)
            supplier = round(float(quote["supplier_suggested_amount"]), 2)
            override = False
        elif quote.get("manual_allowed"):
            if not payload.note.strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"订单 {order.order_no} 属规则外退款，批量退款需填写原因",
                )
            amount = round(float(quote["unit_paid"]) * remaining, 2)
            supplier = amount
            override = True
        else:
            raise HTTPException(
                status_code=400,
                detail=f"订单 {order.order_no} 不可退：{quote['reason']}",
            )
        plans.append(
            {
                "order": order,
                "quantity": remaining,
                "amount": amount,
                "supplier": supplier,
                "override": override,
            }
        )
        total_refund += amount
        total_supplier += supplier

    for plan in plans:
        order_service.apply_refund(
            db,
            None,
            plan["order"],
            user,
            quantity=plan["quantity"],
            refund_amount=plan["amount"],
            supplier_amount=plan["supplier"],
            note=payload.note,
            override=plan["override"],
        )
    db.commit()
    return {
        "refunded": order_nos,
        "total_refund": round(total_refund, 2),
        "total_supplier": round(total_supplier, 2),
    }


@router.get("/{order_no}", response_model=AdminOrderOut)
def get_order(
    order_no: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*READ_ROLES)),
) -> dict:
    return _payload(db, _get_order(db, order_no), private=_can_see_private(user))


@router.post("/{order_no}/refund", response_model=AdminOrderOut)
def refund_order(
    order_no: str,
    payload: OrderRefundIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WRITE_ROLES)),
) -> dict:
    order = _get_order(db, order_no)
    order_service.apply_refund(
        db,
        None,
        order,
        user,
        quantity=payload.quantity,
        refund_amount=payload.refund_amount,
        supplier_amount=payload.supplier_amount,
        note=payload.note,
        override=payload.override,
    )
    db.commit()
    return _payload(db, order, private=True)


@router.patch("/{order_no}/customer", response_model=AdminOrderOut)
def update_customer(
    order_no: str,
    payload: OrderCustomerIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WRITE_ROLES)),
) -> dict:
    order = _get_order(db, order_no)
    order_service.update_customer(
        db,
        None,
        order,
        user,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        customer_id_no=payload.customer_id_no,
    )
    db.commit()
    return _payload(db, order, private=True)


@router.get("/{order_no}/notes", response_model=list[OrderNoteOut])
def list_notes(
    order_no: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READ_ROLES)),
) -> list[dict]:
    return note_service.list_notes(db, _get_order(db, order_no))


@router.post("/{order_no}/notes", response_model=OrderNoteOut)
def add_note(
    order_no: str,
    payload: OrderNoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WRITE_ROLES)),
) -> dict:
    note = note_service.add_note(
        db, _get_order(db, order_no), user, kind=payload.kind, content=payload.content
    )
    db.commit()
    db.refresh(note)
    return note_service._payload(note)


@router.delete("/{order_no}/notes/{note_id}", response_model=list[OrderNoteOut])
def delete_note(
    order_no: str,
    note_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*WRITE_ROLES)),
) -> list[dict]:
    order = _get_order(db, order_no)
    note_service.delete_note(db, order, user, note_id)
    db.commit()
    return note_service.list_notes(db, order)
