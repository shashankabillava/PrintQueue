from datetime import datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field


# ---------- Auth ----------
class UserRegister(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    phone: str = Field(..., min_length=7, max_length=20)
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["student", "shopkeeper"] = "student"
    # Optional shop fields when role == "shopkeeper"
    shop_name: str | None = Field(default=None, max_length=150)
    shop_code: str | None = Field(default=None, max_length=16)
    shop_address: str | None = Field(default=None, max_length=255)
    campus_area: str | None = Field(default="Main Campus", max_length=100)
    upi_id: str | None = Field(default=None, max_length=120)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    phone: str
    role: str
    is_active: bool
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    shop_id: int | None = None


# ---------- Shop & Pricing ----------
class ShopPricingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bw_single_price: Decimal
    bw_double_price: Decimal
    color_single_price: Decimal
    color_double_price: Decimal
    a4_multiplier: Decimal
    a3_multiplier: Decimal
    letter_multiplier: Decimal
    legal_multiplier: Decimal
    binding_fee: Decimal
    updated_at: datetime


class ShopPricingUpdate(BaseModel):
    bw_single_price: Decimal = Field(..., ge=Decimal("0.10"), le=Decimal("500.00"))
    bw_double_price: Decimal = Field(..., ge=Decimal("0.10"), le=Decimal("500.00"))
    color_single_price: Decimal = Field(..., ge=Decimal("0.50"), le=Decimal("1000.00"))
    color_double_price: Decimal = Field(..., ge=Decimal("0.50"), le=Decimal("1000.00"))
    a4_multiplier: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0.50"), le=Decimal("10.00"))
    a3_multiplier: Decimal = Field(default=Decimal("2.00"), ge=Decimal("0.50"), le=Decimal("10.00"))
    letter_multiplier: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0.50"), le=Decimal("10.00"))
    legal_multiplier: Decimal = Field(default=Decimal("1.25"), ge=Decimal("0.50"), le=Decimal("10.00"))
    binding_fee: Decimal = Field(default=Decimal("20.00"), ge=Decimal("0.00"), le=Decimal("500.00"))


class ShopUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    address: str | None = Field(default=None, min_length=3, max_length=255)
    campus_area: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, min_length=7, max_length=20)
    upi_id: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    operating_hours: str | None = Field(default=None, max_length=100)
    is_open: bool | None = None
    supports_color: bool | None = None
    pages_per_minute: int | None = Field(default=None, ge=1, le=200)


class ShopOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    name: str
    code: str
    address: str
    campus_area: str
    phone: str
    upi_id: str
    description: str
    operating_hours: str
    is_open: bool
    supports_color: bool
    pages_per_minute: int
    active_queue_count: int = 0
    estimated_wait_minutes: int = 0
    pricing: ShopPricingOut | None = None


class PriceEstimateRequest(BaseModel):
    page_count: int = Field(..., ge=1, le=5000)
    color_mode: Literal["bw", "color"]
    print_side: Literal["single", "double"]
    paper_size: Literal["A4", "A3", "Letter", "Legal"] = "A4"
    copies: int = Field(default=1, ge=1, le=500)
    binding: bool = False


class PriceEstimateResponse(BaseModel):
    unit_page_price: Decimal
    paper_multiplier: Decimal
    pages_billed: int
    copies: int
    print_subtotal: Decimal
    binding_fee: Decimal
    total_amount: Decimal


# ---------- Documents ----------
class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_filename: str
    file_size_bytes: int
    page_count: int
    storage_backend: str
    created_at: datetime


# ---------- Orders ----------
ORDER_STATUSES = (
    "Pending",
    "Accepted",
    "Processing",
    "Ready for Pickup",
    "Collected",
    "Rejected",
    "Cancelled",
)


class OrderStatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    note: str
    created_at: datetime


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    amount: Decimal
    method: str
    upi_id: str
    upi_uri: str
    transaction_ref: str | None
    status: str
    paid_at: datetime | None
    created_at: datetime


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_code: str
    token_number: str
    token_seq: int
    student_id: int
    student_name: str = ""
    student_phone: str = ""
    shop_id: int
    shop_name: str = ""
    shop_address: str = ""
    shop_upi_id: str = ""
    document: DocumentOut
    color_mode: str
    print_side: str
    paper_size: str
    copies: int
    page_range: str
    selected_pages_count: int
    binding: bool
    special_instructions: str
    unit_page_price: Decimal
    total_amount: Decimal
    status: str
    rejection_reason: str | None
    queue_priority: int
    queue_position: int | None = None
    estimated_minutes: int
    estimated_ready_at: datetime | None
    pickup_code: str
    pickup_qr_payload: str = ""
    qr_verified: bool
    collected_at: datetime | None
    created_at: datetime
    updated_at: datetime
    payment: PaymentOut | None = None
    status_history: list[OrderStatusHistoryOut] = []


class OrderStatusUpdateRequest(BaseModel):
    status: Literal["Accepted", "Processing", "Ready for Pickup", "Collected", "Rejected", "Cancelled"]
    note: str = Field(default="", max_length=255)
    rejection_reason: str | None = Field(default=None, max_length=500)


class OrderPriorityUpdateRequest(BaseModel):
    queue_priority: int = Field(..., ge=-10, le=100)


class VerifyCollectionRequest(BaseModel):
    qr_payload: str | None = Field(default=None, max_length=255)
    pickup_code: str | None = Field(default=None, max_length=32)
    token_number: str | None = Field(default=None, max_length=32)


# ---------- Payments ----------
class UpiSubmitRequest(BaseModel):
    transaction_ref: str = Field(..., min_length=4, max_length=120)


class PaymentVerifyRequest(BaseModel):
    status: Literal["paid", "failed"]
    note: str = Field(default="", max_length=255)


# ---------- Notifications ----------
class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int | None
    title: str
    message: str
    notif_type: str
    is_read: bool
    created_at: datetime
