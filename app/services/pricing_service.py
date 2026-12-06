from decimal import Decimal, ROUND_HALF_UP
from fastapi import HTTPException, status

from app.models import ShopPricing
from app.schemas import PriceEstimateResponse


def _round_currency(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_order_price(
    pricing: ShopPricing | None,
    page_count: int,
    color_mode: str,
    print_side: str,
    paper_size: str,
    copies: int,
    binding: bool = False,
) -> PriceEstimateResponse:
    """Calculate exact printing cost based on shop pricing configuration."""
    if pricing is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shop pricing is not configured yet",
        )

    rate_map = {
        ("bw", "single"): Decimal(pricing.bw_single_price),
        ("bw", "double"): Decimal(pricing.bw_double_price),
        ("color", "single"): Decimal(pricing.color_single_price),
        ("color", "double"): Decimal(pricing.color_double_price),
    }
    base_rate = rate_map.get((color_mode, print_side))
    if base_rate is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid color mode or print side")

    multiplier_map = {
        "A4": Decimal(pricing.a4_multiplier),
        "A3": Decimal(pricing.a3_multiplier),
        "Letter": Decimal(pricing.letter_multiplier),
        "Legal": Decimal(pricing.legal_multiplier),
    }
    paper_multiplier = multiplier_map.get(paper_size)
    if paper_multiplier is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid paper size")

    unit_page_price = _round_currency(base_rate * paper_multiplier)
    print_subtotal = _round_currency(unit_page_price * Decimal(page_count) * Decimal(copies))
    binding_fee = _round_currency(Decimal(pricing.binding_fee) * Decimal(copies)) if binding else Decimal("0.00")
    total_amount = _round_currency(print_subtotal + binding_fee)

    return PriceEstimateResponse(
        unit_page_price=unit_page_price,
        paper_multiplier=paper_multiplier,
        pages_billed=page_count,
        copies=copies,
        print_subtotal=print_subtotal,
        binding_fee=binding_fee,
        total_amount=total_amount,
    )
