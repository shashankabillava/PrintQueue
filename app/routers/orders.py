from datetime import datetime, timezone
from typing import Literal
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, require_shopkeeper, require_student
from app.database import get_db
from app.models import Document, Order, OrderStatusHistory, Payment, Shop, User
from app.schemas import (
    DocumentOut,
    OrderOut,
    OrderPriorityUpdateRequest,
    OrderStatusHistoryOut,
    OrderStatusUpdateRequest,
    PaymentOut,
    VerifyCollectionRequest,
)
from app.services.notification_service import notify_user
from app.services.pdf_service import parse_page_range
from app.services.pricing_service import calculate_order_price
from app.services.qr_service import (
    build_pickup_payload,
    build_upi_uri,
    generate_pickup_credentials,
    generate_qr_data_url,
    parse_pickup_payload,
)
from app.services.queue_service import (
    ACTIVE_QUEUE_STATUSES,
    ALLOWED_TRANSITIONS,
    generate_shop_token,
    get_order_queue_position,
    recalculate_shop_etas,
)


router = APIRouter(prefix="/api/orders", tags=["Orders & Queue"])


class OrderCreateRequest(BaseModel):
    shop_id: int
    document_id: int
    color_mode: Literal["bw", "color"] = "bw"
    print_side: Literal["single", "double"] = "single"
    paper_size: Literal["A4", "A3", "Letter", "Legal"] = "A4"
    copies: int = Field(default=1, ge=1, le=500)
    page_range: str = Field(default="all", max_length=64)
    binding: bool = False
    special_instructions: str = Field(default="", max_length=500)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def serialize_order(db: Session, order: Order) -> OrderOut:
    queue_pos = get_order_queue_position(db, order)
    pickup_payload = build_pickup_payload(order.id, order.token_number, order.pickup_secret)
    return OrderOut(
        id=order.id,
        order_code=order.order_code,
        token_number=order.token_number,
        token_seq=order.token_seq,
        student_id=order.student_id,
        student_name=order.student.full_name if order.student else "",
        student_phone=order.student.phone if order.student else "",
        shop_id=order.shop_id,
        shop_name=order.shop.name if order.shop else "",
        shop_address=order.shop.address if order.shop else "",
        shop_upi_id=order.shop.upi_id if order.shop else "",
        document=DocumentOut.model_validate(order.document),
        color_mode=order.color_mode,
        print_side=order.print_side,
        paper_size=order.paper_size,
        copies=order.copies,
        page_range=order.page_range,
        selected_pages_count=order.selected_pages_count,
        binding=order.binding,
        special_instructions=order.special_instructions,
        unit_page_price=order.unit_page_price,
        total_amount=order.total_amount,
        status=order.status,
        rejection_reason=order.rejection_reason,
        queue_priority=order.queue_priority,
        queue_position=queue_pos,
        estimated_minutes=order.estimated_minutes,
        estimated_ready_at=order.estimated_ready_at,
        pickup_code=order.pickup_code,
        pickup_qr_payload=pickup_payload,
        qr_verified=order.qr_verified,
        collected_at=order.collected_at,
        created_at=order.created_at,
        updated_at=order.updated_at,
        payment=PaymentOut.model_validate(order.payment) if order.payment else None,
        status_history=[OrderStatusHistoryOut.model_validate(h) for h in order.status_history],
    )


def _load_order_with_relations(db: Session, order_id: int) -> Order | None:
    return (
        db.query(Order)
        .options(
            joinedload(Order.student),
            joinedload(Order.shop),
            joinedload(Order.document),
            joinedload(Order.payment),
            joinedload(Order.status_history),
        )
        .filter(Order.id == order_id)
        .first()
    )


def _authorize_order_view(db: Session, order: Order, user: User) -> None:
    if user.role == "student" and order.student_id == user.id:
        return
    if user.role == "shopkeeper":
        shop = db.query(Shop).filter(Shop.owner_id == user.id).first()
        if shop and order.shop_id == shop.id:
            return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You are not authorized to access this order",
    )


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreateRequest,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Place a new printing order, generate a unique shop token, and create a UPI payment record."""
    shop = db.query(Shop).options(joinedload(Shop.pricing)).filter(Shop.id == payload.shop_id).first()
    if not shop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Printing shop not found")
    if not shop.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{shop.name} is currently closed and not accepting orders",
        )
    if payload.color_mode == "color" and not shop.supports_color:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{shop.name} supports Black & White printing only",
        )

    doc = db.query(Document).filter(Document.id == payload.document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded document not found")
    if doc.uploader_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only place orders using documents you uploaded",
        )

    normalized_range, selected_pages = parse_page_range(payload.page_range, doc.page_count)
    price = calculate_order_price(
        pricing=shop.pricing,
        page_count=selected_pages,
        color_mode=payload.color_mode,
        print_side=payload.print_side,
        paper_size=payload.paper_size,
        copies=payload.copies,
        binding=payload.binding,
    )

    token_number, token_seq = generate_shop_token(db, shop)
    order_code = f"ORD-{_utc_now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    pickup_secret, pickup_code = generate_pickup_credentials()

    order = Order(
        order_code=order_code,
        token_number=token_number,
        token_seq=token_seq,
        student_id=current_user.id,
        shop_id=shop.id,
        document_id=doc.id,
        color_mode=payload.color_mode,
        print_side=payload.print_side,
        paper_size=payload.paper_size,
        copies=payload.copies,
        page_range=normalized_range,
        selected_pages_count=selected_pages,
        binding=payload.binding,
        special_instructions=payload.special_instructions.strip(),
        unit_page_price=price.unit_page_price,
        total_amount=price.total_amount,
        status="Pending",
        pickup_secret=pickup_secret,
        pickup_code=pickup_code,
    )
    db.add(order)
    db.flush()

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status="Pending",
            note="Order placed by student and added to shop queue.",
            changed_by_id=current_user.id,
        )
    )

    upi_uri = build_upi_uri(
        upi_id=shop.upi_id,
        shop_name=shop.name,
        amount=price.total_amount,
        token_number=token_number,
        order_code=order_code,
    )
    db.add(
        Payment(
            order_id=order.id,
            student_id=current_user.id,
            shop_id=shop.id,
            amount=price.total_amount,
            method="UPI",
            upi_id=shop.upi_id,
            upi_uri=upi_uri,
            status="unpaid",
        )
    )

    recalculate_shop_etas(db, shop)

    notify_user(
        db=db,
        user_id=shop.owner_id,
        order_id=order.id,
        title=f"New Print Order {token_number}",
        message=(
            f"{current_user.full_name} placed order {token_number} "
            f"({doc.original_filename}, {selected_pages}p x {payload.copies}, Rs. {price.total_amount})."
        ),
        notif_type="info",
    )

    db.commit()
    loaded = _load_order_with_relations(db, order.id)
    return serialize_order(db, loaded)  # type: ignore[arg-type]


@router.get("", response_model=list[OrderOut])
def list_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    scope: str | None = Query(default=None),  # active | history
    search: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List orders for the current student or shopkeeper."""
    query = db.query(Order).options(
        joinedload(Order.student),
        joinedload(Order.shop),
        joinedload(Order.document),
        joinedload(Order.payment),
        joinedload(Order.status_history),
    )

    if current_user.role == "student":
        query = query.filter(Order.student_id == current_user.id)
    else:
        shop = db.query(Shop).filter(Shop.owner_id == current_user.id).first()
        if not shop:
            return []
        query = query.filter(Order.shop_id == shop.id)

    if status_filter:
        query = query.filter(Order.status == status_filter)
    elif scope == "active":
        query = query.filter(Order.status.in_((*ACTIVE_QUEUE_STATUSES, "Ready for Pickup")))
    elif scope == "history":
        query = query.filter(Order.status.in_(("Collected", "Rejected", "Cancelled")))

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.join(Order.document).filter(
            or_(
                Order.token_number.ilike(term),
                Order.order_code.ilike(term),
                Order.pickup_code.ilike(term),
                Document.original_filename.ilike(term),
            )
        )

    if current_user.role == "shopkeeper" and scope == "active":
        orders = query.order_by(Order.queue_priority.desc(), Order.token_seq.asc()).all()
    else:
        orders = query.order_by(Order.created_at.desc()).all()

    return [serialize_order(db, o) for o in orders]


@router.get("/track/{token_or_code}")
def track_order_public(token_or_code: str, db: Session = Depends(get_db)):
    """Track live queue position, status timeline, and ETA by token number or order code."""
    key = token_or_code.strip().upper()
    order = (
        db.query(Order)
        .options(
            joinedload(Order.shop),
            joinedload(Order.status_history),
            joinedload(Order.payment),
        )
        .filter(or_(Order.token_number == key, Order.order_code == key))
        .order_by(Order.created_at.desc())
        .first()
    )
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No order found for this token or code")

    queue_pos = get_order_queue_position(db, order)
    return {
        "order_id": order.id,
        "order_code": order.order_code,
        "token_number": order.token_number,
        "shop_name": order.shop.name if order.shop else "",
        "shop_address": order.shop.address if order.shop else "",
        "status": order.status,
        "rejection_reason": order.rejection_reason,
        "queue_position": queue_pos,
        "estimated_minutes": order.estimated_minutes,
        "estimated_ready_at": order.estimated_ready_at,
        "payment_status": order.payment.status if order.payment else "unpaid",
        "qr_verified": order.qr_verified,
        "collected_at": order.collected_at,
        "status_history": [OrderStatusHistoryOut.model_validate(h) for h in order.status_history],
    }


@router.post("/verify-collection", response_model=OrderOut)
def verify_collection_qr(
    payload: VerifyCollectionRequest,
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Verify QR payload or backup pickup code to mark a Ready for Pickup order as Collected."""
    shopkeeper, shop = shopkeeper_ctx
    order: Order | None = None

    if payload.qr_payload and payload.qr_payload.strip():
        parsed = parse_pickup_payload(payload.qr_payload.strip())
        if not parsed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid QR code format. Expected Print Queue pickup QR.",
            )
        order_id, token_number, secret = parsed
        order = _load_order_with_relations(db, order_id)
        if (
            not order
            or order.shop_id != shop.id
            or order.token_number != token_number
            or order.pickup_secret != secret
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="QR verification failed: code does not match an order at this shop.",
            )
    elif payload.pickup_code and payload.pickup_code.strip():
        code = payload.pickup_code.strip().upper()
        query = (
            db.query(Order)
            .options(
                joinedload(Order.student),
                joinedload(Order.shop),
                joinedload(Order.document),
                joinedload(Order.payment),
                joinedload(Order.status_history),
            )
            .filter(Order.shop_id == shop.id, Order.pickup_code == code)
        )
        if payload.token_number and payload.token_number.strip():
            query = query.filter(Order.token_number == payload.token_number.strip().upper())
        order = query.first()
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No matching order found for this pickup verification code.",
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either qr_payload or pickup_code to verify collection",
        )

    if order.status == "Collected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order {order.token_number} has already been collected.",
        )
    if order.status != "Ready for Pickup":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order {order.token_number} is currently '{order.status}'. It must be 'Ready for Pickup' before collection.",
        )

    if order.payment and order.payment.status != "paid":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Payment for order {order.token_number} is '{order.payment.status}'. "
                "Please verify UPI payment before releasing the printout."
            ),
        )

    order.qr_verified = True
    order.status = "Collected"
    order.collected_at = _utc_now()
    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status="Collected",
            note="Pickup QR verified by shopkeeper and printout handed over.",
            changed_by_id=shopkeeper.id,
        )
    )
    notify_user(
        db=db,
        user_id=order.student_id,
        order_id=order.id,
        title=f"Order {order.token_number} Collected",
        message=f"Your printout from {shop.name} has been verified via QR and marked as Collected.",
        notif_type="success",
    )

    db.commit()
    reloaded = _load_order_with_relations(db, order.id)
    return serialize_order(db, reloaded)  # type: ignore[arg-type]


@router.get("/{order_id}", response_model=OrderOut)
def get_order_detail(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get detailed order information for an authorized student or shopkeeper."""
    order = _load_order_with_relations(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    _authorize_order_view(db, order, current_user)
    return serialize_order(db, order)


@router.get("/{order_id}/pickup-qr")
def get_order_pickup_qr(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return QR code image data URL and backup code for QR-based collection verification."""
    order = _load_order_with_relations(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    _authorize_order_view(db, order, current_user)

    payload = build_pickup_payload(order.id, order.token_number, order.pickup_secret)
    return {
        "order_id": order.id,
        "token_number": order.token_number,
        "pickup_code": order.pickup_code,
        "pickup_qr_payload": payload,
        "qr_data_url": generate_qr_data_url(payload),
        "status": order.status,
        "qr_verified": order.qr_verified,
    }


@router.patch("/{order_id}/status", response_model=OrderOut)
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Advance or reject/cancel an order and recalculate queue ETAs."""
    order = _load_order_with_relations(db, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if current_user.role == "student":
        if order.student_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
        if payload.status != "Cancelled" or order.status != "Pending":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Students can only cancel an order while it is still Pending",
            )
    else:
        shop = db.query(Shop).filter(Shop.owner_id == current_user.id).first()
        if not shop or order.shop_id != shop.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if payload.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot transition order from '{order.status}' to '{payload.status}'",
        )

    if payload.status == "Collected":
        if order.payment and order.payment.status != "paid":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verify payment before marking order as Collected",
            )
        order.collected_at = _utc_now()

    if payload.status == "Rejected":
        order.rejection_reason = (payload.rejection_reason or payload.note or "Rejected by shopkeeper").strip()

    order.status = payload.status
    note = payload.note.strip() or f"Order status updated to {payload.status}."
    if payload.status == "Rejected" and order.rejection_reason:
        note = f"Rejected: {order.rejection_reason}"

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status=payload.status,
            note=note[:255],
            changed_by_id=current_user.id,
        )
    )

    if order.shop:
        recalculate_shop_etas(db, order.shop)

    # Trigger notification to student or shopkeeper
    if current_user.role == "shopkeeper":
        notif_type = "info"
        title = f"Order {order.token_number}: {payload.status}"
        msg = f"Your print order at {order.shop.name} is now '{payload.status}'."
        if payload.status == "Ready for Pickup":
            notif_type = "success"
            title = f"Printout Ready! Token {order.token_number}"
            msg = (
                f"Your document '{order.document.original_filename}' is printed and ready for pickup "
                f"at {order.shop.name}. Show your QR pass (Code: {order.pickup_code}) at the counter."
            )
        elif payload.status == "Rejected":
            notif_type = "danger"
            msg = f"Order {order.token_number} at {order.shop.name} was rejected: {order.rejection_reason}"
        elif payload.status == "Accepted":
            notif_type = "info"
            msg = (
                f"Order {order.token_number} was accepted by {order.shop.name}. "
                f"Estimated ready time: ~{order.estimated_minutes} min."
            )
        notify_user(db, order.student_id, title, msg, notif_type=notif_type, order_id=order.id)
    elif payload.status == "Cancelled" and order.shop:
        notify_user(
            db,
            order.shop.owner_id,
            f"Order {order.token_number} Cancelled",
            f"Student cancelled order {order.token_number}.",
            notif_type="warning",
            order_id=order.id,
        )

    db.commit()
    reloaded = _load_order_with_relations(db, order.id)
    return serialize_order(db, reloaded)  # type: ignore[arg-type]


@router.patch("/{order_id}/priority", response_model=OrderOut)
def update_order_priority(
    order_id: int,
    payload: OrderPriorityUpdateRequest,
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Allow shopkeeper to adjust queue priority for an active order."""
    _user, shop = shopkeeper_ctx
    order = _load_order_with_relations(db, order_id)
    if not order or order.shop_id != shop.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    if order.status not in ACTIVE_QUEUE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Priority can only be adjusted for active queued orders",
        )
    order.queue_priority = payload.queue_priority
    recalculate_shop_etas(db, shop)
    db.commit()
    reloaded = _load_order_with_relations(db, order.id)
    return serialize_order(db, reloaded)  # type: ignore[arg-type]
