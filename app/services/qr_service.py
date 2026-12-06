import base64
from decimal import Decimal
import io
import secrets
from urllib.parse import quote
import qrcode


def generate_pickup_credentials() -> tuple[str, str]:
    """Return (pickup_secret, 6-char uppercase backup pickup_code)."""
    secret = secrets.token_urlsafe(18)
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(6))
    return secret, code


def build_pickup_payload(order_id: int, token_number: str, pickup_secret: str) -> str:
    """Create canonical QR verification payload for order collection."""
    return f"PQPICKUP|{order_id}|{token_number}|{pickup_secret}"


def parse_pickup_payload(payload: str) -> tuple[int, str, str] | None:
    """Parse PQPICKUP|<order_id>|<token_number>|<pickup_secret> payload."""
    parts = (payload or "").strip().split("|")
    if len(parts) != 4 or parts[0] != "PQPICKUP":
        return None
    if not parts[1].isdigit():
        return None
    return int(parts[1]), parts[2], parts[3]


def build_upi_uri(
    upi_id: str,
    shop_name: str,
    amount: Decimal,
    token_number: str,
    order_code: str,
) -> str:
    """Build a standard NPCI UPI deep-link URI."""
    pa = quote(upi_id.strip(), safe="@._-")
    pn = quote(shop_name.strip()[:50])
    am = f"{Decimal(amount):.2f}"
    tn = quote(f"PrintQueue {token_number} ({order_code})")
    return f"upi://pay?pa={pa}&pn={pn}&am={am}&cu=INR&tn={tn}"


def generate_qr_data_url(data: str) -> str:
    """Render a QR code PNG and return it as a base64 data URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
