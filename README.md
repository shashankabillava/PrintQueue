# Print Queue — Online Print Booking and Queue Management System

Print Queue is a full-stack web application that connects students with local campus printing shops. Students upload PDFs remotely, configure print options, get live cost estimates and digital queue tokens, pay via UPI, and collect printouts using QR verification.

## Technology Stack
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5
- **Backend:** Python, FastAPI
- **ORM & Database:** SQLAlchemy (SQLite for local dev, MySQL for production)
- **File Storage:** Pluggable storage backend (Local folder for dev, Firebase Storage for production)
- **PDF & QR:** `pypdf` (automatic page counting), `qrcode[pil]` (UPI & Pickup QR generation)

## Quick Start (Local Development)

1. Activate the virtual environment and start the server:
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
2. Open `http://127.0.0.1:8000` in your browser.
3. API docs are available at `http://127.0.0.1:8000/docs`.

### Demo Accounts (Auto-Seeded)
- **Student:** `student@campus.edu` / `student123`
- **Shopkeeper 1 (Campus Xerox):** `shop1@printqueue.edu` / `shop123`
- **Shopkeeper 2 (Library Studio):** `shop2@printqueue.edu` / `shop123`

## Production Configuration (MySQL + Firebase Storage)
Copy `.env.example` to `.env` and set:
```env
DATABASE_URL=mysql+pymysql://user:password@localhost:3306/print_queue
STORAGE_BACKEND=firebase
FIREBASE_CREDENTIALS_PATH=/path/to/serviceAccountKey.json
FIREBASE_STORAGE_BUCKET=your-project.appspot.com
```

## Running Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
