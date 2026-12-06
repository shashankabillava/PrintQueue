from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import get_optional_user
from app.config import BASE_DIR
from app.models import User


templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
router = APIRouter(tags=["Pages"])


@router.get("/", response_class=HTMLResponse)
def home_page(request: Request, user: User | None = Depends(get_optional_user)):
    return templates.TemplateResponse(request, "index.html", {"user": user})


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        target = "/shopkeeper" if user.role == "shopkeeper" else "/student"
        return RedirectResponse(url=target, status_code=302)
    return templates.TemplateResponse(request, "login.html", {"user": None})


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        target = "/shopkeeper" if user.role == "shopkeeper" else "/student"
        return RedirectResponse(url=target, status_code=302)
    return templates.TemplateResponse(request, "register.html", {"user": None})


@router.get("/student", response_class=HTMLResponse)
def student_dashboard_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user.role != "student":
        return RedirectResponse(url="/shopkeeper", status_code=302)
    return templates.TemplateResponse(request, "student_dashboard.html", {"user": user})


@router.get("/shopkeeper", response_class=HTMLResponse)
def shopkeeper_dashboard_page(request: Request, user: User | None = Depends(get_optional_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if user.role != "shopkeeper":
        return RedirectResponse(url="/student", status_code=302)
    return templates.TemplateResponse(request, "shopkeeper_dashboard.html", {"user": user})


@router.get("/track", response_class=HTMLResponse)
def track_order_page(
    request: Request,
    token: str = "",
    user: User | None = Depends(get_optional_user),
):
    return templates.TemplateResponse(
        request,
        "track_order.html",
        {"user": user, "initial_token": token},
    )
