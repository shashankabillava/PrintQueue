import io
from pathlib import Path
import tempfile
from fastapi.testclient import TestClient
from pypdf import PdfWriter
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.main import app


def make_pdf_bytes(pages: int = 5) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_pq.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LOCAL_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "SEED_DEMO_DATA", False)
    monkeypatch.setattr("app.main.init_db", lambda: None)

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def _register_user(client: TestClient, payload: dict) -> dict:
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_public_pages(client: TestClient):
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/login").status_code == 200
    assert client.get("/register").status_code == 200
    assert client.get("/track").status_code == 200


def test_end_to_end_booking_independent_queues_upi_and_qr(client: TestClient):
    # 1. Register 2 shopkeepers (2 independent shops) and 2 students
    sk1 = _register_user(
        client,
        {
            "full_name": "Shop Owner One",
            "email": "owner1@test.edu",
            "phone": "9000000001",
            "password": "password123",
            "role": "shopkeeper",
            "shop_name": "Alpha Prints",
            "shop_code": "ALP",
            "shop_address": "Block A",
            "upi_id": "alpha@okaxis",
        },
    )
    sk2 = _register_user(
        client,
        {
            "full_name": "Shop Owner Two",
            "email": "owner2@test.edu",
            "phone": "9000000002",
            "password": "password123",
            "role": "shopkeeper",
            "shop_name": "Beta Prints",
            "shop_code": "BET",
            "shop_address": "Block B",
            "upi_id": "beta@okicici",
        },
    )
    st1 = _register_user(
        client,
        {
            "full_name": "Student One",
            "email": "student1@test.edu",
            "phone": "9111111111",
            "password": "password123",
            "role": "student",
        },
    )
    st2 = _register_user(
        client,
        {
            "full_name": "Student Two",
            "email": "student2@test.edu",
            "phone": "9222222222",
            "password": "password123",
            "role": "student",
        },
    )

    shop1_id = sk1["shop_id"]
    shop2_id = sk2["shop_id"]

    # 2. Invalid file upload is rejected; valid 5-page PDF succeeds
    bad_upload = client.post(
        "/api/documents/upload",
        headers=_auth_header(st1["access_token"]),
        files={"file": ("notes.txt", b"not a pdf", "text/plain")},
    )
    assert bad_upload.status_code == 400

    corrupt_upload = client.post(
        "/api/documents/upload",
        headers=_auth_header(st1["access_token"]),
        files={"file": ("broken.pdf", b"%PDF-1.4\ncorrupt", "application/pdf")},
    )
    assert corrupt_upload.status_code == 400

    pdf_bytes = make_pdf_bytes(5)
    doc_res = client.post(
        "/api/documents/upload",
        headers=_auth_header(st1["access_token"]),
        files={"file": ("assignment.pdf", pdf_bytes, "application/pdf")},
    )
    assert doc_res.status_code == 201, doc_res.text
    doc = doc_res.json()
    assert doc["page_count"] == 5

    # 3. Price estimate calculation (5 pages, color single A3 = 10.00 * 2.00 = 20.00/page * 5 * 2 copies + 20*2 binding = 240.00)
    est_res = client.post(
        f"/api/shops/{shop1_id}/calculate-price",
        json={
            "page_count": 5,
            "color_mode": "color",
            "print_side": "single",
            "paper_size": "A3",
            "copies": 2,
            "binding": True,
        },
    )
    assert est_res.status_code == 200
    est = est_res.json()
    assert float(est["unit_page_price"]) == 20.00
    assert float(est["binding_fee"]) == 40.00
    assert float(est["total_amount"]) == 240.00

    # 4. Student 1 places order at Shop 1 & another order at Shop 2 -> independent queues!
    o1_res = client.post(
        "/api/orders",
        headers=_auth_header(st1["access_token"]),
        json={
            "shop_id": shop1_id,
            "document_id": doc["id"],
            "color_mode": "bw",
            "print_side": "double",
            "paper_size": "A4",
            "copies": 2,
            "page_range": "1-4",
            "binding": False,
        },
    )
    assert o1_res.status_code == 201, o1_res.text
    o1 = o1_res.json()
    assert o1["token_number"] == "ALP-001"
    assert o1["selected_pages_count"] == 4
    assert float(o1["total_amount"]) == 12.00  # 4 pages * 1.50 * 2 copies
    assert o1["queue_position"] == 1

    # Second order at Shop 1 gets ALP-002 and queue_position == 2
    o2_res = client.post(
        "/api/orders",
        headers=_auth_header(st1["access_token"]),
        json={
            "shop_id": shop1_id,
            "document_id": doc["id"],
            "color_mode": "bw",
            "print_side": "single",
            "paper_size": "A4",
            "copies": 1,
        },
    )
    assert o2_res.status_code == 201
    o2 = o2_res.json()
    assert o2["token_number"] == "ALP-002"
    assert o2["queue_position"] == 2

    # Order at Shop 2 gets BET-001 and queue_position == 1 (independent queue)
    doc2_res = client.post(
        "/api/documents/upload",
        headers=_auth_header(st2["access_token"]),
        files={"file": ("lab.pdf", make_pdf_bytes(3), "application/pdf")},
    )
    doc2 = doc2_res.json()
    o3_res = client.post(
        "/api/orders",
        headers=_auth_header(st2["access_token"]),
        json={
            "shop_id": shop2_id,
            "document_id": doc2["id"],
            "color_mode": "bw",
            "print_side": "single",
            "paper_size": "A4",
            "copies": 1,
        },
    )
    assert o3_res.status_code == 201
    o3 = o3_res.json()
    assert o3["token_number"] == "BET-001"
    assert o3["queue_position"] == 1

    # 5. Document access control: owner & target shopkeeper allowed, outsiders forbidden
    assert client.get(f"/api/documents/{doc['id']}/download", headers=_auth_header(st1["access_token"])).status_code == 200
    assert client.get(f"/api/documents/{doc['id']}/download", headers=_auth_header(sk1["access_token"])).status_code == 200
    assert client.get(f"/api/documents/{doc['id']}/download", headers=_auth_header(st2["access_token"])).status_code == 403
    assert client.get(f"/api/documents/{doc['id']}/download", headers=_auth_header(sk2["access_token"])).status_code == 403

    # 6. Order lifecycle: Pending -> Accepted -> Processing -> Ready for Pickup
    assert client.patch(
        f"/api/orders/{o1['id']}/status",
        headers=_auth_header(sk1["access_token"]),
        json={"status": "Collected"},  # invalid jump
    ).status_code == 400

    for next_status in ("Accepted", "Processing", "Ready for Pickup"):
        r = client.patch(
            f"/api/orders/{o1['id']}/status",
            headers=_auth_header(sk1["access_token"]),
            json={"status": next_status},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == next_status

    # Student 1 received Ready for Pickup notification
    notifs = client.get("/api/notifications", headers=_auth_header(st1["access_token"])).json()
    assert notifs["unread_count"] >= 1
    assert any("Ready" in n["title"] for n in notifs["notifications"])

    # 7. QR Verification blocked until UPI payment is paid
    qr_data = client.get(f"/api/orders/{o1['id']}/pickup-qr", headers=_auth_header(st1["access_token"])).json()
    assert qr_data["qr_data_url"].startswith("data:image/png;base64,")

    unpaid_verify = client.post(
        "/api/orders/verify-collection",
        headers=_auth_header(sk1["access_token"]),
        json={"qr_payload": qr_data["pickup_qr_payload"]},
    )
    assert unpaid_verify.status_code == 400

    # Student submits UTR, Shopkeeper verifies paid
    submit_upi = client.post(
        f"/api/payments/order/{o1['id']}/submit-upi",
        headers=_auth_header(st1["access_token"]),
        json={"transaction_ref": "UTR987654321"},
    )
    assert submit_upi.status_code == 200
    assert submit_upi.json()["status"] == "submitted"

    verify_pay = client.post(
        f"/api/payments/order/{o1['id']}/verify",
        headers=_auth_header(sk1["access_token"]),
        json={"status": "paid"},
    )
    assert verify_pay.status_code == 200
    assert verify_pay.json()["status"] == "paid"

    # Wrong shopkeeper cannot verify Shop 1's QR
    wrong_sk_verify = client.post(
        "/api/orders/verify-collection",
        headers=_auth_header(sk2["access_token"]),
        json={"qr_payload": qr_data["pickup_qr_payload"]},
    )
    assert wrong_sk_verify.status_code == 400

    # Shopkeeper 1 verifies QR -> Collected
    ok_verify = client.post(
        "/api/orders/verify-collection",
        headers=_auth_header(sk1["access_token"]),
        json={"qr_payload": qr_data["pickup_qr_payload"]},
    )
    assert ok_verify.status_code == 200, ok_verify.text
    collected_order = ok_verify.json()
    assert collected_order["status"] == "Collected"
    assert collected_order["qr_verified"] is True

    # Replay of same QR fails
    replay = client.post(
        "/api/orders/verify-collection",
        headers=_auth_header(sk1["access_token"]),
        json={"qr_payload": qr_data["pickup_qr_payload"]},
    )
    assert replay.status_code == 400

    # 8. Shopkeeper toggles shop closed -> new order rejected
    toggle = client.post("/api/shops/me/toggle-open", headers=_auth_header(sk1["access_token"]))
    assert toggle.status_code == 200
    assert toggle.json()["is_open"] is False

    closed_order = client.post(
        "/api/orders",
        headers=_auth_header(st1["access_token"]),
        json={
            "shop_id": shop1_id,
            "document_id": doc["id"],
            "color_mode": "bw",
            "print_side": "single",
            "paper_size": "A4",
            "copies": 1,
        },
    )
    assert closed_order.status_code == 400

    # 9. Public tracking, simulated UPI + backup code collection on Order 2, and pricing update
    track_res = client.get(f"/api/orders/track/{o2['token_number']}")
    assert track_res.status_code == 200
    assert track_res.json()["token_number"] == o2["token_number"]

    # Shopkeeper updates pricing
    upd_price = client.put(
        "/api/shops/me/pricing",
        headers=_auth_header(sk1["access_token"]),
        json={
            "bw_single_price": "3.00",
            "bw_double_price": "2.00",
            "color_single_price": "12.00",
            "color_double_price": "10.00",
            "a4_multiplier": "1.00",
            "a3_multiplier": "2.00",
            "letter_multiplier": "1.00",
            "legal_multiplier": "1.25",
            "binding_fee": "30.00",
        },
    )
    assert upd_price.status_code == 200
    assert float(upd_price.json()["bw_single_price"]) == 3.00

    # Simulate UPI + Ready + verify via 6-char backup code on o2
    sim_res = client.post(f"/api/payments/order/{o2['id']}/simulate-upi", headers=_auth_header(st1["access_token"]))
    assert sim_res.status_code == 200
    assert sim_res.json()["status"] == "paid"

    for st_step in ("Accepted", "Processing", "Ready for Pickup"):
        assert (
            client.patch(
                f"/api/orders/{o2['id']}/status",
                headers=_auth_header(sk1["access_token"]),
                json={"status": st_step},
            ).status_code
            == 200
        )

    backup_verify = client.post(
        "/api/orders/verify-collection",
        headers=_auth_header(sk1["access_token"]),
        json={"pickup_code": o2["pickup_code"], "token_number": o2["token_number"]},
    )
    assert backup_verify.status_code == 200
    assert backup_verify.json()["status"] == "Collected"

    # Dashboard stats reflect collected orders and revenue
    dash = client.get("/api/shops/me/dashboard", headers=_auth_header(sk1["access_token"])).json()
    assert dash["stats"]["collected"] == 2
    assert float(dash["stats"]["total_revenue"]) > 0

    # Student cancels Pending order o3 at Shop 2
    cancel_res = client.patch(
        f"/api/orders/{o3['id']}/status",
        headers=_auth_header(st2["access_token"]),
        json={"status": "Cancelled"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "Cancelled"


def test_supabase_storage_backend_roundtrip(monkeypatch: pytest.MonkeyPatch):
    import httpx
    from app.storage import SupabaseStorageBackend, get_storage_backend

    stored: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("apikey") == "sb_secret_test"
        assert request.headers.get("Authorization") == "Bearer sb_secret_test"
        path = request.url.path
        if request.method == "POST" and "/storage/v1/object/test-bucket/" in path:
            key = path.split("/storage/v1/object/test-bucket/", 1)[1]
            stored[key] = request.content
            return httpx.Response(200, json={"Key": f"test-bucket/{key}"})
        if request.method == "GET" and "/storage/v1/object/authenticated/test-bucket/" in path:
            key = path.split("/storage/v1/object/authenticated/test-bucket/", 1)[1]
            if key not in stored:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(200, content=stored[key])
        if request.method == "DELETE" and "/storage/v1/object/test-bucket/" in path:
            key = path.split("/storage/v1/object/test-bucket/", 1)[1]
            stored.pop(key, None)
            return httpx.Response(200, json={"message": "Deleted"})
        return httpx.Response(400, json={"error": "unexpected"})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def mock_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", mock_client)
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_KEY", "sb_secret_test")
    monkeypatch.setattr(settings, "SUPABASE_BUCKET", "test-bucket")

    backend = get_storage_backend()
    assert isinstance(backend, SupabaseStorageBackend)

    key = backend.save_bytes(b"%PDF-1.4 sample", "sample.pdf")
    assert key.startswith("documents/") and key.endswith(".pdf")
    assert backend.read_bytes(key) == b"%PDF-1.4 sample"

    backend.delete(key)
    with pytest.raises(FileNotFoundError):
        backend.read_bytes(key)
