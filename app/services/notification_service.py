from sqlalchemy.orm import Session

from app.models import Notification


def notify_user(
    db: Session,
    user_id: int,
    title: str,
    message: str,
    notif_type: str = "info",
    order_id: int | None = None,
) -> Notification:
    """Create an in-app notification for a user."""
    notif = Notification(
        user_id=user_id,
        order_id=order_id,
        title=title,
        message=message,
        notif_type=notif_type,
        is_read=False,
    )
    db.add(notif)
    return notif
