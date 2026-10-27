from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Product, ProductAvailability
from ..services import products as product_service

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("/{product_id}")
def product_detail(product_id: int, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="产品不存在")
    today = datetime.now().date().isoformat()
    slots = (
        db.query(ProductAvailability)
        .filter(
            ProductAvailability.product_id == product.id,
            ProductAvailability.slot_date >= today,
        )
        .order_by(ProductAvailability.slot_date.asc())
        .limit(10)
        .all()
    )
    payload = product_service.serialize(product)
    payload["description"] = product.description or ""
    payload["available_dates"] = [
        {"date": slot.slot_date, "remaining": slot.remaining} for slot in slots
    ]
    return payload
