from datetime import datetime, timezone
from decimal import Decimal
import io
from pypdf import PdfWriter
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.config import settings
from app.models import (
    Document,
    Order,
    OrderStatusHistory,
    Payment,
    Shop,
    ShopPricing,
    User,
)
from app.services.notification_service import notify_user
from app.services.qr_service import build_upi_uri, generate_pickup_credentials
from app.services.queue_service import generate_shop_token, recalculate_shop_etas
from app.storage import get_storage_backend


def _create_sample_pdf_bytes(num_pages: int = 4) -> bytes:
    """Create a valid lightweight multi-page PDF in memory for demo seeding."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def seed_demo_data(db: Session) -> None:
    """Populate initial demo users, shops, and sample orders if database is empty."""
    if db.query(User).count() > 0:
        return

    student = User(
        full_name="Aarav Sharma",
        email="student@campus.edu",
        phone="9876543210",
        password_hash=hash_password("student123"),
        role="student",
    )
    owner1 = User(
        full_name="Rajesh Verma",
        email="shop1@printqueue.edu",
        phone="9811223344",
        password_hash=hash_password("shop123"),
        role="shopkeeper",
    )
    owner2 = User(
        full_name="Meera Nair",
        email="shop2@printqueue.edu",
        phone="9822334455",
        password_hash=hash_password("shop123"),
        role="shopkeeper",
    )
    db.add_all([student, owner1, owner2])
    db.flush()

    shop1 = Shop(
        owner_id=owner1.id,
        name="Campus Xerox & Print Hub",
        code="CPX",
        address="Shop 4, Engineering Block A",
        campus_area="North Academic Wing",
        phone="9811223344",
        upi_id="campusxerox@okaxis",
        description="High-speed laser B&W & color printing, thesis binding, and express assignment queue.",
        operating_hours="08:00 AM - 09:00 PM",
        is_open=True,
        supports_color=True,
        pages_per_minute=20,
    )
    shop2 = Shop(
        owner_id=owner2.id,
        name="Central Library Print Studio",
        code="LIB",
        address="Ground Floor, Central Library",
        campus_area="Library Complex",
        phone="9822334455",
        upi_id="libraryprint@okicici",
        description="Quiet print pickup counter right outside the reading hall. Double-sided specialists.",
        operating_hours="09:00 AM - 07:30 PM",
        is_open=True,
        supports_color=True,
        pages_per_minute=14,
    )
    db.add_all([shop1, shop2])
    db.flush()

    db.add_all(
        [
            ShopPricing(
                shop_id=shop1.id,
                bw_single_price=Decimal("2.00"),
                bw_double_price=Decimal("1.50"),
                color_single_price=Decimal("10.00"),
                color_double_price=Decimal("8.50"),
                binding_fee=Decimal("25.00"),
            ),
            ShopPricing(
                shop_id=shop2.id,
                bw_single_price=Decimal("1.50"),
                bw_double_price=Decimal("1.25"),
                color_single_price=Decimal("9.00"),
                color_double_price=Decimal("7.50"),
                binding_fee=Decimal("20.00"),
            ),
        ]
    )
    db.flush()

    # Seed sample PDF documents + orders so dashboards look informative right away
    storage = get_storage_backend()
    pdf_bytes = _create_sample_pdf_bytes(6)
    key1 = storage.save_bytes(pdf_bytes, "OS_Lab_Manual_Unit3.pdf")
    key2 = storage.save_bytes(_create_sample_pdf_bytes(10), "DBMS_Project_Report.pdf")

    doc1 = Document(
        uploader_id=student.id,
        original_filename="OS_Lab_Manual_Unit3.pdf",
        storage_key=key1,
        storage_backend=settings.STORAGE_BACKEND.lower(),
        file_size_bytes=len(pdf_bytes),
        page_count=6,
    )
    doc2 = Document(
        uploader_id=student.id,
        original_filename="DBMS_Project_Report.pdf",
        storage_key=key2,
        storage_backend=settings.STORAGE_BACKEND.lower(),
        file_size_bytes=len(pdf_bytes),
        page_count=10,
    )
    db.add_all([doc1, doc2])
    db.flush()

    # Order 1: Ready for Pickup + Paid (can immediately test QR verification)
    tok1, seq1 = generate_shop_token(db, shop1)
    sec1, code1 = generate_pickup_credentials()
    order1 = Order(
        order_code="ORD-DEMO-1001",
        token_number=tok1,
        token_seq=seq1,
        student_id=student.id,
        shop_id=shop1.id,
        document_id=doc1.id,
        color_mode="bw",
        print_side="double",
        paper_size="A4",
        copies=1,
        page_range="all",
        selected_pages_count=6,
        binding=False,
        special_instructions="Please staple top-left corner.",
        unit_page_price=Decimal("1.50"),
        total_amount=Decimal("9.00"),
        status="Ready for Pickup",
        estimated_minutes=0,
        pickup_secret=sec1,
        pickup_code=code1,
    )
    db.add(order1)
    db.flush()
    db.add_all(
        [
            OrderStatusHistory(order_id=order1.id, status="Pending", note="Order placed by student."),
            OrderStatusHistory(order_id=order1.id, status="Accepted", note="Accepted into print queue."),
            OrderStatusHistory(order_id=order1.id, status="Processing", note="Printing started."),
            OrderStatusHistory(order_id=order1.id, status="Ready for Pickup", note="Printed and ready at counter."),
        ]
    )
    db.add(
        Payment(
            order_id=order1.id,
            student_id=student.id,
            shop_id=shop1.id,
            amount=Decimal("9.00"),
            method="UPI",
            upi_id=shop1.upi_id,
            upi_uri=build_upi_uri(shop1.upi_id, shop1.name, Decimal("9.00"), tok1, order1.order_code),
            transaction_ref="UPI-DEMO-908172",
            status="paid",
            paid_at=datetime.now(timezone.utc),
        )
    )
    notify_user(
        db,
        student.id,
        f"Printout Ready! Token {tok1}",
        f"Your document 'OS_Lab_Manual_Unit3.pdf' is ready at {shop1.name}. Backup Code: {code1}",
        notif_type="success",
        order_id=order1.id,
    )

    # Order 2: Processing in Shop 1's queue
    tok2, seq2 = generate_shop_token(db, shop1)
    sec2, code2 = generate_pickup_credentials()
    order2 = Order(
        order_code="ORD-DEMO-1002",
        token_number=tok2,
        token_seq=seq2,
        student_id=student.id,
        shop_id=shop1.id,
        document_id=doc2.id,
        color_mode="color",
        print_side="single",
        paper_size="A4",
        copies=1,
        page_range="all",
        selected_pages_count=10,
        binding=True,
        special_instructions="Spiral bind with transparent front cover.",
        unit_page_price=Decimal("10.00"),
        total_amount=Decimal("125.00"),
        status="Processing",
        pickup_secret=sec2,
        pickup_code=code2,
    )
    db.add(order2)
    db.flush()
    db.add_all(
        [
            OrderStatusHistory(order_id=order2.id, status="Pending", note="Order placed by student."),
            OrderStatusHistory(order_id=order2.id, status="Accepted", note="Accepted by shopkeeper."),
            OrderStatusHistory(order_id=order2.id, status="Processing", note="Currently printing color pages."),
        ]
    )
    db.add(
        Payment(
            order_id=order2.id,
            student_id=student.id,
            shop_id=shop1.id,
            amount=Decimal("125.00"),
            method="UPI",
            upi_id=shop1.upi_id,
            upi_uri=build_upi_uri(shop1.upi_id, shop1.name, Decimal("125.00"), tok2, order2.order_code),
            status="unpaid",
        )
    )

    recalculate_shop_etas(db, shop1)
    db.commit()
