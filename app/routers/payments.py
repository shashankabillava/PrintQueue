from datetime import datetime, timezone
from decimal import Decimal
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, require_shopkeeper, require_student
from app.database import get_db
from app.models import Order, Payment, Shop, User
from app.schemas import PaymentOut, PaymentVerifyRequest, UpiSubmitRequest
from app.services.notification_service import notify_user
from app.services.qr_service import generate_qr_data_url


router = APIRouter(prefix="/api/payments", tags=["Payments (UPI)"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _authorize_payment_order(db: Session, order: Order, user: User) -> None:
    if user.role == "student" and order.student_id == user.id:
        return
    if user.role == "shopkeeper":
        shop = db.query(Shop).filter(Shop.owner_id == user.id).first()
        if shop and order.shop_id == shop.id:
            return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this payment")


@router.get("")
def list_payments(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List payment records for the logged-in shopkeeper or student."""
    query = db.query(Payment).join(Order)
    if current_user.role == "student":
        query = query.filter(Payment.student_id == current_user.id)
    else:
        shop = db.query(Shop).filter(Shop.owner_id == current_user.id).first()
        if not shop:
            return {"payments": [], "summary": {"total_paid": "0.00", "pending_verification": 0, "unpaid": 0}}
        query = query.filter(Payment.shop_id == shop.id)

    records = query.order_by(Payment.created_at.desc()).all()
    items = []
    total_paid = Decimal("0.00")
    pending_verification = 0
    unpaid = 0

    for p in records:
        order = db.query(Order).options(joinedload(Order.student)).filter(Order.id == p.order_id).first()
        if p.status == "paid":
            total_paid += Decimal(p.amount)
        elif p.status == "submitted":
            pending_verification += 1
        elif p.status == "unpaid":
            unpaid += 1

        items.append(
            {
                "id": p.id,
                "order_id": p.order_id,
                "token_number": order.token_number if order else "",
                "order_code": order.order_code if order else "",
                "order_status": order.status if order else "",
                "student_name": order.student.full_name if order and order.student else "",
                "amount": str(p.amount),
                "method": p.method,
                "upi_id": p.upi_id,
                "transaction_ref": p.transaction_ref,
                "status": p.status,
                "paid_at": p.paid_at,
                "created_at": p.created_at,
            }
        )

    return {
        "payments": items,
        "summary": {
            "total_paid": str(total_paid),
            "pending_verification": pending_verification,
            "unpaid": unpaid,
        },
    }


@router.get("/order/{order_id}")
def get_order_payment_details(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get UPI payment details and scannable UPI QR code for an order."""
    order = db.query(Order).options(joinedload(Order.payment), joinedload(Order.shop)).filter(Order.id == order_id).first()
    if not order or not order.payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")
    _authorize_payment_order(db, order, current_user)

    payment = order.payment
    return {
        "payment": PaymentOut.model_validate(payment),
        "token_number": order.token_number,
        "order_code": order.order_code,
        "shop_name": order.shop.name if order.shop else "",
        "upi_qr_data_url": generate_qr_data_url(payment.upi_uri),
    }


@router.post("/order/{order_id}/submit-upi", response_model=PaymentOut)
def submit_upi_reference(
    order_id: int,
    payload: UpiSubmitRequest,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Student submits UPI transaction reference / UTR number for shopkeeper verification."""
    order = db.query(Order).options(joinedload(Order.payment), joinedload(Order.shop)).filter(Order.id == order_id).first()
    if not order or not order.payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")
    if order.student_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    if order.payment.status == "paid":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payment is already verified as paid")

    order.payment.transaction_ref = payload.transaction_ref.strip()
    order.payment.status = "submitted"

    if order.shop:
        notify_user(
            db=db,
            user_id=order.shop.owner_id,
            order_id=order.id,
            title=f"UPI Payment Submitted ({order.token_number})",
            message=(
                f"{current_user.full_name} submitted UPI ref '{order.payment.transaction_ref}' "
                f"for Rs. {order.payment.amount}. Please verify."
            ),
            notif_type="info",
        )

    db.commit()
    db.refresh(order.payment)
    return PaymentOut.model_validate(order.payment)


@router.post("/order/{order_id}/simulate-upi", response_model=PaymentOut)
def simulate_instant_upi_payment(
    order_id: int,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Demo/local-testing endpoint to simulate an instant successful UPI gateway callback."""
    order = db.query(Order).options(joinedload(Order.payment), joinedload(Order.shop)).filter(Order.id == order_id).first()
    if not order or not order.payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")
    if order.student_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    if order.payment.status == "paid":
        return PaymentOut.model_validate(order.payment)

    order.payment.transaction_ref = f"UPI-{uuid.uuid4().hex[:10].upper()}"
    order.payment.status = "paid"
    order.payment.paid_at = _utc_now()

    if order.shop:
        notify_user(
            db=db,
            user_id=order.shop.owner_id,
            order_id=order.id,
            title=f"UPI Payment Received ({order.token_number})",
            message=f"Received Rs. {order.payment.amount} via UPI (Ref: {order.payment.transaction_ref}).",
            notif_type="success",
        )

    db.commit()
    db.refresh(order.payment)
    return PaymentOut.model_validate(order.payment)


@router.post("/order/{order_id}/verify", response_model=PaymentOut)
def verify_payment_by_shopkeeper(
    order_id: int,
    payload: PaymentVerifyRequest,
    shopkeeper_ctx: tuple[User, Shop] = Depends(require_shopkeeper),
    db: Session = Depends(get_db),
):
    """Shopkeeper verifies a submitted UPI payment (or marks paid/failed)."""
    shopkeeper, shop = shopkeeper_ctx
    order = db.query(Order).options(joinedload(Order.payment)).filter(Order.id == order_id).first()
    if not order or not order.payment or order.shop_id != shop.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")

    order.payment.status = payload.status
    order.payment.verified_by_id = shopkeeper.id
    if payload.status == "paid":
        order.payment.paid_at = _utc_now()
        if not order.payment.transaction_ref:
            order.payment.transaction_ref = f"VERIFIED-{uuid.uuid4().hex[:6].upper()}"
        notify_user(
            db=db,
            user_id=order.student_id,
            order_id=order.id,
            title=f"Payment Confirmed ({order.token_number})",
            message=f"{shop.name} confirmed your payment of Rs. {order.payment.amount}.",
            notif_type="success",
        )
    else:
        notify_user(
            db=db,
            user_id=order.student_id,
            order_id=order.id,
            title=f"Payment Verification Failed ({order.token_number})",
            message=(
                f"{shop.name} could not verify your UPI payment. "
                f"{payload.note or 'Please re-submit a valid transaction reference.'}"
            ),
            notif_type="danger",
        )

    db.commit()
    db.refresh(order.payment)
    return PaymentOut.model_validate(order.payment)
