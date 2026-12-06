from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, settings
from app.database import SessionLocal, init_db
from app.routers import auth, documents, notifications, orders, pages, payments, shops
from app.seed import seed_demo_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Path(settings.LOCAL_UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    init_db()
    if settings.SEED_DEMO_DATA:
        db = SessionLocal()
        try:
            seed_demo_data(db)
        finally:
            db.close()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description="Online Print Booking and Digital Queue Management System",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(shops.router)
app.include_router(documents.router)
app.include_router(orders.router)
app.include_router(payments.router)
app.include_router(notifications.router)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": settings.APP_NAME, "storage": settings.STORAGE_BACKEND}
