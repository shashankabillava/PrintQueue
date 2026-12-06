from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.auth import require_shopkeeper
from app.database import get_db
from app.models import Order, Payment, Shop, ShopPricing, User
from app.schemas import (
    PriceEstimateRequest,
    PriceEstimateResponse,
    ShopOut,
    ShopPricingOut,
    ShopPricingUpdate,
    ShopUpdate,
)
from app.services.pricing_service import calculate_order_price
from app.services.queue_service import get_shop_queue_summary, recalculate_shop_etas


router = APIRouter(prefix="/api/shops", tags=["Printing Shops"])


def serialize_shop(db: Session, shop: Shop) -> ShopOut:
    active_count, wait_mins = get_shop_queue_summary(db, shop)
    return ShopOut(
        id=shop.id,
        owner_id=shop.owner_id,
        name=shop.name,
        code=shop.code,
        address=shop.address,
        campus_area=shop.campus_area,
        phone=shop.phone,
        upi_id=shop.upi_id,
        description=shop.description,
        operating_hours=shop.operating_hours,
        is_open=shop.is_open,
        supports_color=shop.supports_color,
        pages_per_minute=shop.pages_per_minute,
        active_queue_count=active_count,
        estimated_wait_minutes=wait_mins,
        pricing=ShopPricingOut.model_validate(shop.pricing) if shop.pricing else None,
    )


@router.get("", response_model=list[ShopOut])
def list_shops(
    search: str | None = Query(default=None),
    open_only: bool = Query(default=False),
    color_only: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Browse available printing shops with real-time queue length and pricing."""
    query = db.query(Shop).options(joinedload(Shop.pricing))
    if open_only:
        query = query.filter(Shop.is_open.is_(True))
    if color_only:
        query = query.filter(Shop.supports_color.is_(True))
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Shop.name.ilike(term),
                Shop.address.ilike(term),
                Shop.campus_area.ilike(term),
                Shop.code.ilike(term),
            )
        )
    shops = query.order_by(Shop.is_open.desc(), Shop.name.asc()).all()
    return [serialize_shop(db, shop) for shop in shops]


@router.get("/me/dashboard")
def get_shopkeeper_dashboard(
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Return statistics, queue summary, and shop configuration for the logged-in shopkeeper."""
    _user, shop = shopkeeper_ctx
    shop_orders = db.query(Order).filter(Order.shop_id == shop.id).all()

    today_utc = datetime.now(timezone.utc).date()
    counts = {
        "Pending": 0,
        "Accepted": 0,
        "Processing": 0,
        "Ready for Pickup": 0,
        "Collected": 0,
        "Rejected": 0,
        "Cancelled": 0,
    }
    today_orders = 0
    for order in shop_orders:
        counts[order.status] = counts.get(order.status, 0) + 1
        created = order.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if created.date() == today_utc:
            today_orders += 1

    paid_payments = (
        db.query(Payment)
        .filter(Payment.shop_id == shop.id, Payment.status == "paid")
        .all()
    )
    total_revenue = sum((Decimal(p.amount) for p in paid_payments), Decimal("0.00"))
    pending_verification_count = (
        db.query(Payment)
        .filter(Payment.shop_id == shop.id, Payment.status == "submitted")
        .count()
    )

    active_count, est_wait = get_shop_queue_summary(db, shop)
    return {
        "shop": serialize_shop(db, shop),
        "stats": {
            "total_orders": len(shop_orders),
            "today_orders": today_orders,
            "pending": counts["Pending"],
            "accepted": counts["Accepted"],
            "processing": counts["Processing"],
            "ready_for_pickup": counts["Ready for Pickup"],
            "collected": counts["Collected"],
            "rejected": counts["Rejected"],
            "active_queue_count": active_count,
            "estimated_wait_minutes": est_wait,
            "total_revenue": str(total_revenue),
            "pending_payment_verifications": pending_verification_count,
        },
    }


@router.put("/me", response_model=ShopOut)
def update_my_shop(
    payload: ShopUpdate,
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Update shop profile, open status, UPI ID, or printer speed."""
    _user, shop = shopkeeper_ctx
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(shop, field, value.strip() if isinstance(value, str) else value)

    if "pages_per_minute" in update_data:
        recalculate_shop_etas(db, shop)

    db.commit()
    db.refresh(shop)
    return serialize_shop(db, shop)


@router.post("/me/toggle-open", response_model=ShopOut)
def toggle_shop_open(
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Quickly toggle shop open/closed status."""
    _user, shop = shopkeeper_ctx
    shop.is_open = not shop.is_open
    db.commit()
    db.refresh(shop)
    return serialize_shop(db, shop)


@router.put("/me/pricing", response_model=ShopPricingOut)
def update_my_pricing(
    payload: ShopPricingUpdate,
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Configure printing prices and paper multipliers for the shop."""
    _user, shop = shopkeeper_ctx
    pricing = shop.pricing
    if pricing is None:
        pricing = ShopPricing(shop_id=shop.id)
        db.add(pricing)

    for field, value in payload.model_dump().items():
        setattr(pricing, field, value)

    db.commit()
    db.refresh(pricing)
    return ShopPricingOut.model_validate(pricing)


@router.get("/{shop_id}", response_model=ShopOut)
def get_shop_detail(shop_id: int, db: Session = Depends(get_db)):
    """Get detailed shop info, pricing, and current queue length."""
    shop = db.query(Shop).options(joinedload(Shop.pricing)).filter(Shop.id == shop_id).first()
    if not shop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printing shop not found")
    return serialize_shop(db, shop)


@router.post("/{shop_id}/calculate-price", response_model=PriceEstimateResponse)
def estimate_print_price(
    shop_id: int,
    payload: PriceEstimateRequest,
    db: Session = Depends(get_db),
):
    """Calculate printing cost for a given shop and configuration."""
    shop = db.query(Shop).options(joinedload(Shop.pricing)).filter(Shop.id == shop_id).first()
    if not shop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printing shop not found")
    if payload.color_mode == "color" and not shop.supports_color:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This shop currently supports Black & White printing only",
        )
    return calculate_order_price(
        pricing=shop.pricing,
        page_count=payload.page_count,
        color_mode=payload.color_mode,
        print_side=payload.print_side,
        paper_size=payload.paper_size,
        copies=payload.copies,
        binding=payload.binding,
    )
