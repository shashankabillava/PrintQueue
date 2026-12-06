from datetime import datetime, timedelta, timezone
import math
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Order, Shop


ACTIVE_QUEUE_STATUSES = ("Pending", "Accepted", "Processing")

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "Pending": {"Accepted", "Rejected", "Cancelled"},
    "Accepted": {"Processing", "Ready for Pickup", "Rejected", "Cancelled"},
    "Processing": {"Ready for Pickup", "Rejected"},
    "Ready for Pickup": {"Collected"},
    "Collected": set(),
    "Rejected": set(),
    "Cancelled": set(),
}


def generate_shop_token(db: Session, shop: Shop) -> tuple[str, int]:
    """Generate the next unique token number within a shop's independent queue."""
    # Ensure counter stays ahead of any existing rows even under concurrent tests
    max_seq = db.query(func.max(Order.token_seq)).filter(Order.shop_id == shop.id).scalar() or 0
    next_seq = max(shop.token_counter, max_seq) + 1
    shop.token_counter = next_seq
    token_number = f"{shop.code.upper()}-{next_seq:03d}"
    return token_number, next_seq


def get_ordered_active_queue(db: Session, shop_id: int) -> list[Order]:
    """Return active queued orders for a shop ordered by priority desc, then FIFO token_seq asc."""
    return (
        db.query(Order)
        .filter(Order.shop_id == shop_id, Order.status.in_(ACTIVE_QUEUE_STATUSES))
        .order_by(Order.queue_priority.desc(), Order.token_seq.asc())
        .all()
    )


def recalculate_shop_etas(db: Session, shop: Shop) -> dict[int, tuple[int, int]]:
    """
    Recompute queue positions and estimated completion times for all active orders in a shop.
    Returns mapping: order_id -> (queue_position, estimated_minutes).
    """
    active_orders = get_ordered_active_queue(db, shop.id)
    ppm = max(shop.pages_per_minute or 15, 1)
    now = datetime.now(timezone.utc)
    cumulative_minutes = 0.0
    results: dict[int, tuple[int, int]] = {}

    for idx, order in enumerate(active_orders, start=1):
        total_pages = max(order.selected_pages_count * order.copies, 1)
        # Job time = print time + 1 min handling/setup (less if already Processing)
        print_mins = total_pages / ppm
        setup_mins = 0.5 if order.status == "Processing" else 1.5
        job_mins = print_mins + setup_mins
        cumulative_minutes += job_mins
        est_mins = max(1, math.ceil(cumulative_minutes))

        order.estimated_minutes = est_mins
        order.estimated_ready_at = now + timedelta(minutes=est_mins)
        results[order.id] = (idx, est_mins)

    return results


def get_shop_queue_summary(db: Session, shop: Shop) -> tuple[int, int]:
    """Return (active_queue_count, estimated_wait_minutes_for_new_order) for a shop."""
    active_orders = get_ordered_active_queue(db, shop.id)
    if not active_orders:
        return 0, 0
    ppm = max(shop.pages_per_minute or 15, 1)
    total_pages = sum(max(o.selected_pages_count * o.copies, 1) for o in active_orders)
    est_wait = max(1, math.ceil((total_pages / ppm) + len(active_orders) * 1.0))
    return len(active_orders), est_wait


def get_order_queue_position(db: Session, order: Order) -> int | None:
    """Return 1-based queue position if order is active in the queue, else None."""
    if order.status not in ACTIVE_QUEUE_STATUSES:
        return None
    active_orders = get_ordered_active_queue(db, order.shop_id)
    for idx, item in enumerate(active_orders, start=1):
        if item.id == order.id:
            return idx
    return None
