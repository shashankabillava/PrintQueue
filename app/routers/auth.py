import re
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.auth import (
    COOKIE_NAME,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.database import get_db
from app.models import Shop, ShopPricing, User
from app.schemas import AuthResponse, UserLogin, UserOut, UserRegister


router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 12,
    )


def _generate_unique_shop_code(db: Session, requested_code: str | None, shop_name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]", "", (requested_code or shop_name)[:4]).upper() or "SHP"
    candidate = base
    suffix = 1
    while db.query(Shop).filter(Shop.code == candidate).first() is not None:
        candidate = f"{base[:3]}{suffix}"
        suffix += 1
    return candidate


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: UserRegister, response: Response, db: Session = Depends(get_db)):
    """Register a new student or shopkeeper account."""
    existing = db.query(User).filter(User.email == payload.email.lower()).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    if payload.role == "shopkeeper":
        if not payload.shop_name or not payload.shop_address or not payload.upi_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Shopkeepers must provide shop_name, shop_address, and upi_id",
            )

    user = User(
        full_name=payload.full_name.strip(),
        email=payload.email.lower(),
        phone=payload.phone.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()

    shop_id: int | None = None
    if payload.role == "shopkeeper":
        shop_code = _generate_unique_shop_code(db, payload.shop_code, payload.shop_name or "SHOP")
        shop = Shop(
            owner_id=user.id,
            name=payload.shop_name.strip(),  # type: ignore[union-attr]
            code=shop_code,
            address=payload.shop_address.strip(),  # type: ignore[union-attr]
            campus_area=(payload.campus_area or "Main Campus").strip(),
            phone=payload.phone.strip(),
            upi_id=payload.upi_id.strip(),  # type: ignore[union-attr]
            description="Local campus printing center connected with Print Queue.",
        )
        db.add(shop)
        db.flush()

        pricing = ShopPricing(shop_id=shop.id)
        db.add(pricing)
        shop_id = shop.id

    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.role)
    _set_auth_cookie(response, token)
    return AuthResponse(access_token=token, user=UserOut.model_validate(user), shop_id=shop_id)


@router.post("/login", response_model=AuthResponse)
def login(payload: UserLogin, response: Response, db: Session = Depends(get_db)):
    """Authenticate an existing user and issue a JWT."""
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated",
        )

    shop_id = user.shop.id if user.role == "shopkeeper" and user.shop else None
    token = create_access_token(user.id, user.role)
    _set_auth_cookie(response, token)
    return AuthResponse(access_token=token, user=UserOut.model_validate(user), shop_id=shop_id)


@router.post("/logout")
def logout(response: Response):
    """Clear authentication cookie."""
    response.delete_cookie(key=COOKIE_NAME)
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=AuthResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user profile."""
    shop_id = current_user.shop.id if current_user.role == "shopkeeper" and current_user.shop else None
    token = create_access_token(current_user.id, current_user.role)
    return AuthResponse(access_token=token, user=UserOut.model_validate(current_user), shop_id=shop_id)
